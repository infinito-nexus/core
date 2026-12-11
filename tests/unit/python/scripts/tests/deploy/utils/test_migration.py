from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import jinja2

from cli.meta.roles.services.called import required_role_ids
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.env.parser import parse_static_env
from utils.github.variant.baseline import BASELINE_FLOOR
from utils.roles.mapping import ROLE_FILE_META_SERVICES

HELPER = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "utils" / "migration.sh"
STAGES = PROJECT_ROOT / "tasks" / "stages"
TEST_ROLES = "test-e2e-"
COMPAT = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "utils" / "compat.sh"
DEFAULTS = PROJECT_ROOT / "default.env"
FIXTURES = Path(__file__).parent / "fixtures"
TEARDOWN = Path("cli/administration/deploy/development/down.py")
TEARDOWN_KEEP = '["down", "--remove-orphans"]'
TEARDOWN_DROP = '["down", "--remove-orphans", "-v"]'
TAG = "v1.2.3"
ORIGIN = "https://example.invalid/infinito-nexus/core.git"
GIT_ISOLATION = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "migration-test",
    "GIT_AUTHOR_EMAIL": "migration-test@example.invalid",
    "GIT_COMMITTER_NAME": "migration-test",
    "GIT_COMMITTER_EMAIL": "migration-test@example.invalid",
}
OLD_LOADER = (
    'if [[ "${INFINITO_ENV_LOADED:-}" == "1" ]]; then return 0; fi\n'
    'touch "$(dirname "${BASH_SOURCE[0]}")/../../../.env"\n'
)
OBSERVING_LOADER = (
    'printf "%s|%s" "${INFINITO_DOMAIN-unset}" "${INFINITO_DISTRO-unset}"'
    ' >"$(dirname "${BASH_SOURCE[0]}")/../../../observed"\n'
)
LOADED = {
    "INFINITO_ENV_LOADED": "1",  # nocheck: env-loader-internal-guard
    "INFINITO_ENV_LOADED_FILE": "/tree-under-test/.env",  # nocheck: env-loader-internal-guard
    "INFINITO_ENV_LOADED_MTIME": "1",  # nocheck: env-loader-internal-guard
    "INFINITO_ENV_LOADED_DISTRO": "debian",  # nocheck: env-loader-internal-guard
}


def _compat(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(COMPAT), *args],
        capture_output=True,
        text=True,
        check=True,
    )


def _apply_pacman_conf(content: str | None) -> str | None:
    with tempfile.TemporaryDirectory() as root:
        conf = Path(root) / "etc" / "pacman.conf"
        if content is not None:
            conf.parent.mkdir()
            conf.write_text(content, encoding="utf-8")
        _compat("apply", root)
        if not conf.exists():
            return None
        return conf.read_text(encoding="utf-8")  # nocheck: cache-read


def _copied_helper(root: str, source: str) -> Path:
    """Args:
        root: directory that stands in for the tree under test.
        source: the migration.sh text to place there.

    Returns:
        the copied helper, next to the real compat.sh, default.env and the
        Python packages that read it.
    """
    utils = Path(root) / "scripts" / "tests" / "deploy" / "utils"
    utils.mkdir(parents=True)
    helper = utils / HELPER.name
    helper.write_text(source, encoding="utf-8")
    (utils / COMPAT.name).write_text(read_text(str(COMPAT)), encoding="utf-8")
    (Path(root) / DEFAULTS.name).write_text(read_text(str(DEFAULTS)), encoding="utf-8")
    for package in ("cli", "utils"):
        (Path(root) / package).symlink_to(PROJECT_ROOT / package)
    return helper


def _observed(
    helper: Path, inherited: dict[str, str]
) -> tuple[subprocess.CompletedProcess[str], str]:
    """Args:
        helper: the migration.sh under test.
        inherited: environment the tree under test already loaded.

    Returns:
        The pass 1 run and ``INFINITO_DOMAIN|INFINITO_DISTRO`` as the
        baseline's loader saw them.
    """
    with tempfile.TemporaryDirectory() as tmp:
        baseline = _baseline_tree(tmp, OBSERVING_LOADER)
        result = subprocess.run(
            ["bash", str(FIXTURES / "pass1.sh"), str(helper)],
            env={
                **os.environ,
                **inherited,
                "PYTHON": sys.executable,
                "INFINITO_MIGRATION_BASELINE": TAG,
                "BASELINE_DIR": str(baseline),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        seen = baseline / "observed"
        return result, read_text(str(seen)) if seen.exists() else ""


def _baseline_tree(tmp: str, loader: str, *, gateless: bool = False) -> Path:
    """Args:
        tmp: directory the stand-in checkout lands in.
        loader: the text of its scripts/meta/env/load.sh.
        gateless: leave out the stage files that gate the test roles.

    Returns:
        a stand-in baseline checkout carrying the stage files of the tree
        under test and a teardown that drops the stack volumes.
    """
    baseline = Path(tmp) / "baseline"
    (baseline / "scripts" / "meta" / "env").mkdir(parents=True)
    (baseline / "scripts" / "meta" / "env" / "load.sh").write_text(
        loader, encoding="utf-8"
    )
    if not gateless:
        _stages_here(baseline)
    return baseline


def _teardown(root: Path, text: str) -> Path:
    """Args:
        root: the checkout the stand-in teardown module lands in.
        text: its source.

    Returns:
        the teardown module.
    """
    target = root / TEARDOWN
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def _pass1(
    helper: Path,
    loader: str = "",
    inherited: dict[str, str] | None = None,
    *,
    gateless: bool = False,
) -> tuple[subprocess.CompletedProcess[str], str, bool]:
    """Args:
        helper: the migration.sh under test.
        loader: the text of the baseline's scripts/meta/env/load.sh.
        inherited: environment the tree under test already loaded.
        gateless: hand pass 1 a baseline without the test-gating stage files.

    Returns:
        The pass 1 run, its step summary, and whether the baseline has a .env.
    """
    with tempfile.TemporaryDirectory() as tmp:
        baseline = _baseline_tree(tmp, loader, gateless=gateless)
        summary = Path(tmp) / "summary.md"
        env = {
            **os.environ,
            **(inherited or {}),
            "PYTHON": sys.executable,
            "INFINITO_MIGRATION_BASELINE": TAG,
            "BASELINE_DIR": str(baseline),
            "GITHUB_STEP_SUMMARY": str(summary),
        }
        result = subprocess.run(
            ["bash", str(FIXTURES / "pass1.sh"), str(helper)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        generated = (baseline / ".env").exists()
        if not summary.exists():
            return result, "", generated
        return (
            result,
            summary.read_text(encoding="utf-8"),  # nocheck: cache-read
            generated,
        )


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
    compile_ = jinja2.Environment(autoescape=True).compile_expression
    gated = [
        gate
        for path in sorted(stages.glob("*.yml"))
        for gate in _test_gates(load_yaml_any(path))
    ]
    running = {
        role
        for role, conditions in gated
        if all(compile_(str(condition))(RUNTIME="github") for condition in conditions)
    }
    return running, {role for role, _ in gated}


def _stages_at(ref: str, root: Path) -> bool:
    """Args:
        ref: the git revision whose ``tasks/stages`` files to write.
        root: the checkout they land in.

    Returns:
        whether *ref* is available.
    """

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

    listed = git("ls-tree", "--name-only", ref, "tasks/stages/")
    if listed.returncode != 0:
        return False
    (root / "tasks" / "stages").mkdir(parents=True)
    for path in listed.stdout.split():
        if path.endswith(".yml"):
            (root / path).write_text(
                git("show", f"{ref}:{path}").stdout, encoding="utf-8"
            )
    _teardown(root, git("show", f"{ref}:{TEARDOWN.as_posix()}").stdout)
    return True


def _stages_here(root: Path) -> None:
    """Args:
    root: the checkout the working tree's ``tasks/stages`` files and a
        stand-in teardown that drops the stack volumes land in.
    """
    (root / "tasks" / "stages").mkdir(parents=True)
    for stage in STAGES.glob("*.yml"):
        (root / "tasks" / "stages" / stage.name).write_text(
            read_text(str(stage)), encoding="utf-8"
        )
    _teardown(root, f"compose.run({TEARDOWN_DROP})\n")


def _checkout_fixups(
    root: Path, compat: Path = COMPAT
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(compat), "checkout", str(root)],
        capture_output=True,
        text=True,
        check=False,
    )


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
        runtime="github",
    )
    return {role for role in required if role.startswith(TEST_ROLES)}


def _test_roles_tree(root: Path) -> None:
    """Args:
    root: the checkout the stage files and test role metadata land in.
    """
    _stages_here(root)
    for role in PROJECT_ROOT.glob(f"roles/{TEST_ROLES}*/{ROLE_FILE_META_SERVICES}"):
        target = root / role.relative_to(PROJECT_ROOT)
        target.parent.mkdir(parents=True)
        target.write_text(read_text(str(role)), encoding="utf-8")


def _git_env() -> dict[str, str]:
    """Returns:
    the environment without the caller's GIT_* variables, which a commit
    hook sets to point git at the repository under commit.
    """
    kept = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return {**kept, **GIT_ISOLATION}


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=_git_env(),
        capture_output=True,
        text=True,
        check=False,
    )


def _container_view(source: str) -> tuple[int, str, str]:
    """Args:
        source: the migration.sh text whose migration_checkout runs.

    Returns:
        the checkout's rc, ``origin`` URL, and the rc of ``git rev-parse``
        run inside it once the host repository's .git is out of reach, as in
        the deploy container that mounts only the checkout.
    """
    with tempfile.TemporaryDirectory() as raw:
        repo = Path(raw) / "repo"
        repo.mkdir()
        _git(repo, "init", "--quiet")
        (repo / "marker").write_text("baseline\n", encoding="utf-8")
        _git(repo, "add", "marker")
        _git(repo, "commit", "--quiet", "-m", "baseline")
        _git(repo, "tag", TAG)
        _git(repo, "remote", "add", "origin", ORIGIN)
        helper = repo / HELPER.relative_to(PROJECT_ROOT)
        helper.parent.mkdir(parents=True)
        helper.write_text(source, encoding="utf-8")
        result = subprocess.run(
            ["bash", str(FIXTURES / "checkout.sh"), str(helper)],
            env={
                **_git_env(),
                "INFINITO_MIGRATION_BASELINE": TAG,
                "RUNNER_TEMP": raw,
            },
            capture_output=True,
            text=True,
            check=True,
        )
        rc, _, out = result.stdout.strip().partition("|")
        if int(rc) != 0:
            return int(rc), "", -1
        origin = _git(Path(out), "remote", "get-url", "origin").stdout.strip()
        (repo / ".git").rename(Path(raw) / "unmounted")
        return int(rc), origin, _git(Path(out), "rev-parse", "HEAD").returncode


def _checkout(*, have_tag: bool, fail: str) -> tuple[int, str, str]:
    with tempfile.TemporaryDirectory() as runner_temp:
        env = {
            **os.environ,
            "PATH": f"{FIXTURES / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "INFINITO_MIGRATION_BASELINE": TAG,
            "RUNNER_TEMP": runner_temp,
            "HAVE_TAG": "true" if have_tag else "false",
            "FAIL": fail,
        }
        result = subprocess.run(
            ["bash", str(FIXTURES / "checkout.sh"), str(HELPER)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
    rc, _, out = result.stdout.strip().partition("|")
    return int(rc), out, result.stderr


class TestMigrationCheckout(unittest.TestCase):
    def test_a_failed_tag_fetch_fails_the_checkout(self) -> None:
        rc, out, err = _checkout(have_tag=False, fail="fetch")
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, "")
        self.assertIn(f"cannot fetch baseline tag {TAG}", err)

    def test_a_failed_clone_fails_the_checkout(self) -> None:
        rc, out, err = _checkout(have_tag=True, fail="clone")
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, "")
        self.assertIn(f"cannot check out baseline {TAG}", err)

    def test_a_present_tag_yields_the_checkout_path(self) -> None:
        rc, out, _ = _checkout(have_tag=True, fail="none")
        self.assertEqual(rc, 0)
        self.assertTrue(out.endswith(f"/infinito-baseline-{TAG}"))

    def test_git_works_in_the_checkout_without_the_host_repository(self) -> None:
        rc, origin, rev_parse = _container_view(read_text(str(HELPER)))
        self.assertEqual(rc, 0)
        self.assertEqual(origin, ORIGIN)
        self.assertEqual(rev_parse, 0)

    def test_negative_control_a_linked_worktree_needs_the_host_repository(
        self,
    ) -> None:
        source = read_text(str(HELPER))
        linked = source.replace(
            'clone --quiet --depth=1 --branch "${tag}" "file://${_migration_root}" "${dir}"',
            'worktree add --detach "${dir}" "refs/tags/${tag}"',
        )
        self.assertNotEqual(linked, source)
        rc, _origin, rev_parse = _container_view(linked)
        self.assertEqual(rc, 0)
        self.assertNotEqual(rev_parse, 0)


class TestMigrationCompat(unittest.TestCase):
    SANDBOX_OFF = "[options]\nDisableSandbox\nDownloadUser = alpm\n"

    def test_download_user_is_dropped_where_the_sandbox_is_off(self) -> None:
        lines = _apply_pacman_conf(self.SANDBOX_OFF).splitlines()
        self.assertFalse([line for line in lines if line.startswith("DownloadUser")])
        self.assertIn("DisableSandbox", lines)

    def test_apply_is_idempotent(self) -> None:
        once = _apply_pacman_conf(self.SANDBOX_OFF)
        self.assertEqual(_apply_pacman_conf(once), once)

    def test_download_user_stays_where_the_sandbox_is_on(self) -> None:
        conf = "[options]\nDownloadUser = alpm\n"
        self.assertEqual(_apply_pacman_conf(conf), conf)

    def test_a_system_without_pacman_is_left_alone(self) -> None:
        self.assertIsNone(_apply_pacman_conf(None))

    def test_pass1_summary_names_every_compat_fixup(self) -> None:
        fixups = _compat("list").stdout.split()
        self.assertTrue(fixups)
        result, line, _generated = _pass1(HELPER)
        self.assertEqual(result.returncode, 0, result.stderr)
        for fixup in fixups:
            self.assertIn(fixup, line)

    def test_pass1_fails_when_the_compat_list_fails(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            helper = _copied_helper(root, read_text(str(HELPER)))
            (helper.parent / COMPAT.name).write_text("exit 3\n", encoding="utf-8")
            result, line, _generated = _pass1(helper)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(line, "")


class TestMigrationBaselineEnv(unittest.TestCase):
    def test_a_baseline_loader_keyed_on_the_inherited_flag_generates_its_env(
        self,
    ) -> None:
        result, _line, generated = _pass1(HELPER, OLD_LOADER, LOADED)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(generated)

    def test_negative_control_the_inherited_flag_skips_the_baseline_env(
        self,
    ) -> None:
        source = read_text(str(HELPER))
        kept = "\n".join(
            line
            for line in source.splitlines()
            if "unset INFINITO_ENV_LOADED" not in line
        )
        self.assertNotEqual(kept, source)
        with tempfile.TemporaryDirectory() as root:
            helper = _copied_helper(root, kept)
            result, _line, generated = _pass1(helper, OLD_LOADER, LOADED)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(generated)


class TestBaselineTestStagesOff(unittest.TestCase):
    def _turned_off(self, ref: str | None) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            if ref is None:
                _stages_here(root)
            elif not _stages_at(ref, root):
                self.skipTest(f"{ref} is not fetched")
            stages = root / "tasks" / "stages"
            before, gated = _tested(stages)
            result = _checkout_fixups(root)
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
            result = _checkout_fixups(root)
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
            root = Path(raw) / "baseline"
            root.mkdir()
            compat = Path(raw) / COMPAT.name
            compat.write_text(kept, encoding="utf-8")
            _test_roles_tree(root)
            result = _checkout_fixups(root, compat)
            after = _required_tests(root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("test-e2e-cli", after)

    def test_a_missing_gate_fails_the_fixup_loudly(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _stages_here(root)
            destructor = root / "tasks" / "stages" / "03_destructor.yml"
            lines = read_text(str(destructor)).splitlines(keepends=True)
            gate = next(
                index for index, line in enumerate(lines) if "test-e2e-cli" in line
            )
            destructor.write_text(
                "".join(lines[: gate + 1] + lines[gate + 2 :]), encoding="utf-8"
            )
            result = _checkout_fixups(root)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("test-e2e-cli", result.stderr)

    def test_pass1_fails_on_a_baseline_without_the_test_gates(self) -> None:
        result, line, _generated = _pass1(HELPER, gateless=True)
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
            helper = _copied_helper(root, kept)
            result, _line, _generated = _pass1(helper, gateless=True)
        self.assertEqual(result.returncode, 0, result.stderr)


class TestBaselineStackVolumesKept(unittest.TestCase):
    def test_the_floor_release_keeps_the_stack_volumes_after_the_fixup(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            if not _stages_at(BASELINE_FLOOR, root):
                self.skipTest(f"{BASELINE_FLOOR} is not fetched")
            before = read_text(str(root / TEARDOWN))
            result = _checkout_fixups(root)
            after = (root / TEARDOWN).read_text(encoding="utf-8")  # nocheck: cache-read
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(TEARDOWN_DROP, before)
        self.assertNotIn(TEARDOWN_DROP, after)
        self.assertIn(TEARDOWN_KEEP, after)

    def test_a_baseline_without_the_teardown_fails_the_fixup_loudly(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _stages_here(root)
            _teardown(root, f"compose.run({TEARDOWN_KEEP})\n")
            result = _checkout_fixups(root)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("teardown", result.stderr)

    def test_negative_control_without_the_fixup_the_teardown_drops_the_volumes(
        self,
    ) -> None:
        source = read_text(str(COMPAT))
        kept = source.replace("\tbaseline-stack-volumes-kept\n", "")
        self.assertNotEqual(kept, source)
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw) / "baseline"
            root.mkdir()
            compat = Path(raw) / COMPAT.name
            compat.write_text(kept, encoding="utf-8")
            _stages_here(root)
            result = _checkout_fixups(root, compat)
            after = (root / TEARDOWN).read_text(encoding="utf-8")  # nocheck: cache-read
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(TEARDOWN_DROP, after)


class TestMigrationBaselineDefaults(unittest.TestCase):
    DEFAULT_DOMAIN = parse_static_env(DEFAULTS)["INFINITO_DOMAIN"]
    DEFAULT_DISTRO = parse_static_env(DEFAULTS)["INFINITO_DISTRO"]

    def test_a_default_of_the_tree_under_test_does_not_reach_the_baseline(
        self,
    ) -> None:
        result, seen = _observed(
            HELPER,
            {"INFINITO_DOMAIN": self.DEFAULT_DOMAIN, **LOADED},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(seen.split("|")[0], "unset")

    def test_a_caller_pin_reaches_the_baseline(self) -> None:
        pin = f"pinned.{self.DEFAULT_DOMAIN}"
        result, seen = _observed(HELPER, {"INFINITO_DOMAIN": pin, **LOADED})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(seen.split("|")[0], pin)

    def test_the_row_distro_reaches_the_baseline_even_at_its_default(self) -> None:
        result, seen = _observed(
            HELPER, {"INFINITO_DISTRO": self.DEFAULT_DISTRO, **LOADED}
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(seen.split("|")[1], self.DEFAULT_DISTRO)

    def test_a_missing_default_env_fails_pass1(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            helper = _copied_helper(root, read_text(str(HELPER)))
            (Path(root) / DEFAULTS.name).unlink()
            result, seen = _observed(
                helper, {"INFINITO_DOMAIN": self.DEFAULT_DOMAIN, **LOADED}
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(seen, "")

    def test_negative_control_without_the_strip_the_default_leaks(self) -> None:
        source = read_text(str(HELPER))
        kept = source.replace("_migration_strip_defaults && cd", "cd")
        self.assertNotEqual(kept, source)
        with tempfile.TemporaryDirectory() as root:
            helper = _copied_helper(root, kept)
            result, seen = _observed(
                helper, {"INFINITO_DOMAIN": self.DEFAULT_DOMAIN, **LOADED}
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(seen.split("|")[0], self.DEFAULT_DOMAIN)


if __name__ == "__main__":
    unittest.main()
