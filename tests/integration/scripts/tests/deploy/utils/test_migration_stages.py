from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import jinja2
from ansible.plugins.filter.core import FilterModule as CoreFilters

from cli.meta.roles.services.called import required_role_ids
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.github.variant.baseline import BASELINE_FLOOR
from utils.roles.e2e_cli import E2E_CLI_ROLE, e2e_cli_runs
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from ._migration_helpers import (
    COMPAT,
    HELPER,
    checkout_fixups,
    copied_helper,
    pass1,
    patched_compat,
    stages_at,
    stages_here,
)

TEST_ROLES = "test-e2e-"
TEST_SWITCHES = ("DEPLOY_RUNS_BROWSER_TESTS", "DEPLOY_RUNS_CLI_TESTS")
CI_RUNTIME = "github"


def _lookup(name: str) -> dict:
    """Args:
        name: the lookup plugin a stage gate calls; only ``e2e_cli`` is served.

    Returns:
        what the plugin returns for a CI deploy of the tree under test.
    """
    if name != "e2e_cli":
        raise AssertionError(f"a stage gate calls the unserved lookup {name!r}")
    services = load_yaml_any(
        PROJECT_ROOT / "roles" / E2E_CLI_ROLE / ROLE_FILE_META_SERVICES
    )
    return {
        "role": E2E_CLI_ROLE,
        "runs": e2e_cli_runs({E2E_CLI_ROLE: services}, CI_RUNTIME),
    }


def _test_gates(tasks, inherited: tuple[str, ...] = ()):
    """Args:
        tasks: a parsed task list.
        inherited: the ``when`` conditions of the enclosing blocks.

    Returns:
        ``(role, conditions)`` per task that includes a test role.
    """
    for task in tasks or ():
        if not isinstance(task, dict):
            continue
        when = task.get("when", [])
        gates = (*inherited, *(when if isinstance(when, list) else [when]))
        for key in ("block", "rescue", "always"):
            yield from _test_gates(task.get(key), gates)
        include = task.get("include_role") or task.get("ansible.builtin.include_role")
        role = (include or {}).get("name", "")
        if role.startswith(TEST_ROLES):
            yield role, gates


def _tested(stages: Path) -> tuple[set[str], set[str]]:
    """Args:
        stages: a ``tasks/stages`` directory.

    Returns:
        the test roles a CI deploy of those stages runs, and every gated test
        role.
    """
    environment = jinja2.Environment(autoescape=True)
    environment.filters["bool"] = CoreFilters().filters()["bool"]
    general = load_yaml_any(PROJECT_ROOT / "group_vars" / "all" / "00_general.yml")
    switches = {name: general[name] for name in TEST_SWITCHES}
    gated = [
        gate
        for path in sorted(stages.glob("*.yml"))
        for gate in _test_gates(load_yaml_any(path))
    ]
    running = {
        role
        for role, conditions in gated
        if all(
            environment.compile_expression(str(condition))(
                RUNTIME=CI_RUNTIME, lookup=_lookup, **switches
            )
            for condition in conditions
        )
    }
    return running, {role for role, _ in gated}


def _required_tests(root: Path) -> set[str]:
    """Args:
        root: a checkout carrying ``roles/<test role>/meta/services.yml``.

    Returns:
        the test roles the required-role verifier demands after a CI deploy
        of a web app from that checkout.
    """
    required = required_role_ids(
        roles_dir=root / "roles",
        deployed_role_ids=["web-app-dashboard"],
        runtime=CI_RUNTIME,
    )
    return {role for role in required if role.startswith(TEST_ROLES)}


def _test_roles_tree(root: Path) -> None:
    """Args:
    root: the checkout the stage files and test role metadata land in.
    """
    stages_here(root)
    for role in PROJECT_ROOT.glob(f"roles/{TEST_ROLES}*/{ROLE_FILE_META_SERVICES}"):
        target = root / role.relative_to(PROJECT_ROOT)
        target.parent.mkdir(parents=True)
        target.write_text(read_text(str(role)), encoding="utf-8")


class TestBaselineTestStagesOff(unittest.TestCase):
    def _turned_off(self, ref: str | None) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            if ref is None:
                stages_here(root)
            elif not stages_at(ref, root):
                self.skipTest(f"{ref} is not fetched")
            stages = root / "tasks" / "stages"
            before, gated = _tested(stages)
            result = checkout_fixups(root, COMPAT)
            after, _gated = _tested(stages)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(gated, {"test-e2e-playwright", "test-e2e-cli"})
        self.assertEqual(before, gated)
        self.assertEqual(after, set())

    def test_the_floor_release_runs_no_test_stage_after_the_fixup(self) -> None:
        self._turned_off(BASELINE_FLOOR)

    def test_the_tree_under_test_runs_no_test_stage_after_the_fixup(self) -> None:
        self._turned_off(None)

    def test_the_verifier_demands_no_switched_off_test_role(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _test_roles_tree(root)
            before = _required_tests(root)
            result = checkout_fixups(root, COMPAT)
            after = _required_tests(root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("test-e2e-cli", before)
        self.assertEqual(after, set())

    def test_negative_control_without_the_drop_the_verifier_demands_the_cli(
        self,
    ) -> None:
        source = read_text(str(COMPAT))
        kept = "\n".join(
            line
            for line in source.splitlines()
            if not line.strip().startswith("_compat_required_by_off ")
        )
        self.assertNotEqual(kept, source)
        with tempfile.TemporaryDirectory() as raw:
            root, compat = patched_compat(raw, kept)
            _test_roles_tree(root)
            result = checkout_fixups(root, compat)
            after = _required_tests(root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("test-e2e-cli", after)

    def test_a_missing_gate_fails_the_fixup_loudly(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            stages_here(root)
            destructor = root / "tasks" / "stages" / "03_destructor.yml"
            lines = read_text(str(destructor)).splitlines(keepends=True)
            gate = next(
                index for index, line in enumerate(lines) if "test-e2e-cli" in line
            )
            destructor.write_text(
                "".join(lines[: gate + 1] + lines[gate + 2 :]), encoding="utf-8"
            )
            result = checkout_fixups(root, COMPAT)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("test-e2e-cli", result.stderr)

    def test_pass1_fails_on_a_baseline_without_the_test_gates(self) -> None:
        result, line, _generated = pass1(HELPER, gateless=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("failed", line)

    def test_negative_control_pass1_without_the_checkout_fixup_ignores_the_gates(
        self,
    ) -> None:
        source = read_text(str(HELPER))
        kept = source.replace(
            'compat.sh" checkout "${dir}" || rc=$?', 'compat.sh" list'
        )
        self.assertNotEqual(kept, source)
        with tempfile.TemporaryDirectory() as root:
            helper = copied_helper(root, kept)
            result, _line, _generated = pass1(helper, gateless=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
