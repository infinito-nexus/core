"""Guards around the destructive Matomo bootstrap reset.

``roles/web-app-matomo/tasks/utils/reset_state.yml`` drops and recreates the
application database. These tests evaluate the conditions that gate it rather
than trusting a reading of them.

The conditions are Jinja; they compile with a plain Jinja environment plus a
``bool`` filter shim, since ``bool`` is an Ansible filter.
"""

import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-matomo"
INSTALL_PATH = ROLE / "tasks" / "03_install_path.yml"
RESET_STATE = ROLE / "tasks" / "utils" / "reset_state.yml"
FLAVORS = ROLE / "tasks" / "04_bootstrap" / "flavors"
ATTEMPT_FILES = {
    "compose": FLAVORS / "compose_attempt.yml",
    "swarm": FLAVORS / "swarm_attempt.yml",
}
RESULT_VAR = {
    "compose": "matomo_bootstrap_compose",
    "swarm": "matomo_bootstrap_swarm",
}
CONTAINER_STUB = Path(__file__).parent / "fixtures" / "container.sh"

_TRUTHY = frozenset({"1", "true", "yes", "y", "on"})


def _to_bool(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUTHY


def _env() -> Environment:
    env = Environment(autoescape=True)
    env.filters["bool"] = _to_bool
    return env


def _eval(expressions, context) -> bool:
    env = _env()
    return all(bool(env.compile_expression(expr)(**context)) for expr in expressions)


def _tasks(path):
    return load_yaml_any(str(path)) or []


def _find(tasks, predicate):
    for task in tasks:
        if predicate(task):
            return task
    return None


def _probe(task: dict, config: str | None) -> subprocess.CompletedProcess:
    """
    Args:
        task: the install state probe.
        config: the content of Matomo's config file, None when it is missing.

    Returns:
        The finished probe, its ``container exec`` run locally by a stub.
    """
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["quote"] = shlex.quote
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "container").symlink_to(CONTAINER_STUB)
        path = root / "config.ini.php"
        if config is not None:
            path.write_text(config)
        command = environment.from_string(task["ansible.builtin.shell"]).render(
            MATOMO_LOCAL_CID="matomo", MATOMO_CONFIG=str(path)
        )
        return subprocess.run(
            ["sh", "-c", command],
            env={"PATH": f"{root}{os.pathsep}{os.environ['PATH']}"},
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )


def _reset_include(flavor):
    return _find(
        _tasks(ATTEMPT_FILES[flavor]),
        lambda t: (
            "reset_state.yml" in str(t.get("ansible.builtin.include_tasks") or {})
        ),
    )


def _reset_guard(flavor):
    when = _reset_include(flavor)["when"]
    return when if isinstance(when, list) else [when]


def _state(flavor, *, attempt, previous_rc, installed, stack_host=True):
    context = {
        "IS_STACK_HOST": stack_host,
        "matomo_attempt_index": attempt,
        "matomo_install_state": {"stdout": "installed" if installed else "fresh"},
    }
    if previous_rc is not None:
        context[RESULT_VAR[flavor]] = {"rc": previous_rc}
    return context


class TestResetGateReachability(unittest.TestCase):
    def test_first_attempt_never_resets(self):
        for flavor in ATTEMPT_FILES:
            with self.subTest(flavor=flavor):
                state = _state(flavor, attempt=0, previous_rc=None, installed=False)
                self.assertFalse(_eval(_reset_guard(flavor), state))

    def test_retry_after_a_failed_fresh_install_resets(self):
        for flavor in ATTEMPT_FILES:
            with self.subTest(flavor=flavor):
                state = _state(flavor, attempt=1, previous_rc=3, installed=False)
                self.assertTrue(_eval(_reset_guard(flavor), state))

    def test_installation_present_before_the_play_is_never_reset(self):
        for flavor in ATTEMPT_FILES:
            with self.subTest(flavor=flavor):
                state = _state(flavor, attempt=1, previous_rc=3, installed=True)
                self.assertFalse(_eval(_reset_guard(flavor), state))

    def test_retry_after_success_does_not_reset(self):
        for flavor in ATTEMPT_FILES:
            with self.subTest(flavor=flavor):
                state = _state(flavor, attempt=1, previous_rc=0, installed=False)
                self.assertFalse(_eval(_reset_guard(flavor), state))

    def test_the_install_state_check_is_what_holds_the_gate_shut(self):
        for flavor in ATTEMPT_FILES:
            with self.subTest(flavor=flavor):
                state = _state(flavor, attempt=1, previous_rc=3, installed=True)
                without = [
                    expr
                    for expr in _reset_guard(flavor)
                    if "matomo_install_state" not in expr
                ]
                self.assertEqual(len(without), len(_reset_guard(flavor)) - 1)
                self.assertTrue(_eval(without, state))

    def test_non_stack_host_does_not_reset(self):
        for flavor in ATTEMPT_FILES:
            with self.subTest(flavor=flavor):
                state = _state(
                    flavor, attempt=1, previous_rc=3, installed=False, stack_host=False
                )
                self.assertFalse(_eval(_reset_guard(flavor), state))


class TestAttemptLoopWiring(unittest.TestCase):
    def test_bootstrap_run_is_skipped_once_an_attempt_succeeded(self):
        for flavor, path in ATTEMPT_FILES.items():
            with self.subTest(flavor=flavor):
                runner = _find(
                    _tasks(path),
                    lambda t: "register" in t and t["register"].endswith("_attempt"),
                )
                guard = runner["when"]
                guard = guard if isinstance(guard, list) else [guard]
                self.assertFalse(_eval(guard, {RESULT_VAR[flavor]: {"rc": 0}}))
                self.assertTrue(_eval(guard, {RESULT_VAR[flavor]: {"rc": 3}}))

    def test_attempt_result_is_promoted_to_the_flavor_result_var(self):
        for flavor, path in ATTEMPT_FILES.items():
            with self.subTest(flavor=flavor):
                promote = _find(_tasks(path), lambda t: "ansible.builtin.set_fact" in t)
                self.assertEqual(
                    promote["ansible.builtin.set_fact"][RESULT_VAR[flavor]],
                    "{{ matomo_bootstrap_attempt }}",
                )


class TestInstallStateProbe(unittest.TestCase):
    def setUp(self):
        self.probe = _tasks(INSTALL_PATH)[0]

    def test_an_unreachable_container_fails_instead_of_reading_as_fresh(self):
        self.assertNotIn("failed_when", self.probe)
        self.assertEqual(self.probe["register"], "matomo_install_state")

    def test_the_probe_reports_a_marker_rather_than_an_exit_code(self):
        for config, marker in (
            (None, "fresh"),
            ("[General]\n", "fresh"),
            ("[database]\nhost = db\n", "installed"),
        ):
            with self.subTest(config=config):
                done = _probe(self.probe, config)
                self.assertEqual(
                    (done.returncode, done.stdout.strip()), (0, marker), done.stderr
                )


class TestResetStateSafety(unittest.TestCase):
    def setUp(self):
        self.tasks = _tasks(RESET_STATE)

    def test_the_reset_carries_no_gate_of_its_own(self):
        for task in self.tasks:
            self.assertNotIn("when", task)

    def test_the_drop_lives_in_the_shared_reset_only(self):  # nocheck: test.text-presence -- placement lint over the parsed reset and attempt tasks  # fmt: skip
        self.assertTrue(any("reset_database.php" in str(t) for t in self.tasks))
        for flavor, path in ATTEMPT_FILES.items():
            with self.subTest(flavor=flavor):
                for task in _tasks(path):
                    self.assertNotIn("reset_database.php", str(task))


if __name__ == "__main__":
    unittest.main()
