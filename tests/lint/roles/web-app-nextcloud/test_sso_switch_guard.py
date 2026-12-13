from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

PLUGIN = PROJECT_ROOT / "roles/web-app-nextcloud/tasks/02_manager_ops/06_plugin.yml"
PROBE_TASK = "Read the accounts each OIDC plugin keyed before another one takes over"
WRITE_TASK = "Give the Keycloak user of each sociallogin account its user id"
GUARD_TASK = "Refuse an OIDC plugin switch that gives an existing account a new user id"
SWITCH_TASK = "Guard the accounts an OIDC plugin switch rekeys"


def _tasks() -> list[dict]:
    return load_yaml_any(str(PLUGIN), default_if_missing=[])


def _index(fragment: str) -> int:
    found = [i for i, task in enumerate(_tasks()) if fragment in task.get("name", "")]
    if not found:
        raise AssertionError(f"06_plugin.yml has no task {fragment!r}")
    return found[0]


def _switch() -> dict:
    return _tasks()[_index(SWITCH_TASK)]


def _switch_step(fragment: str) -> dict:
    (step,) = [task for task in _switch()["block"] if fragment in task["name"]]
    return step


class TestSsoSwitchGuard(unittest.TestCase):
    def test_the_guard_runs_after_the_plan_and_before_any_plugin_changes(self):
        order = [
            _index("Plan which plugins need an install"),
            _index(PROBE_TASK),
            _index(SWITCH_TASK),
            _index("Disable the plugins that end up disabled"),
            _index("Install the plugins Nextcloud lacks"),
        ]
        self.assertEqual(order, sorted(order))
        self.assertEqual(
            [_switch_step(WRITE_TASK), _switch_step(GUARD_TASK)], _switch()["block"]
        )


if __name__ == "__main__":
    unittest.main()
