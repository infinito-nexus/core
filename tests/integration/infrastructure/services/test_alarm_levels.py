"""The levels of sys-ctl-alm-router name units and messages other roles really send."""

from __future__ import annotations

import importlib.util
import unittest
from fnmatch import fnmatchcase

from plugins.lookup.unit_name import _build_unit_name
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLES = PROJECT_ROOT / "roles"
ROUTER = ROLES / "sys-ctl-alm-router"


def _script() -> object:
    spec = importlib.util.spec_from_file_location(
        "sys_ctl_alm_router_levels", ROUTER / "files/python/script.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestAlarmLevels(unittest.TestCase):
    def setUp(self) -> None:
        self.levels = load_yaml(ROUTER / ROLE_FILE_META_SERVICES)["router"]["levels"]
        composer = load_yaml(ROLES / "sys-ctl-alm-compose" / ROLE_FILE_VARS_MAIN)
        self.message = composer["SYSTEMCTL_ALARM_COMPOSER_DUMMY_MESSAGE"]

    def test_the_test_alarm_of_a_deployment_is_no_failure(self) -> None:
        self.assertEqual(_script().level_of(self.message, self.levels), "info")

    def test_every_pattern_finds_what_a_role_sends(self) -> None:
        sent = [
            _build_unit_name(role.name, ".1-0.example.org", None)
            for role in ROLES.iterdir()
        ]
        sent.append(self.message)
        patterns = [
            pattern
            for level in self.levels.values()
            for pattern in level.get("units", [])
        ]
        silent = [
            pattern
            for pattern in patterns
            if not any(fnmatchcase(name, pattern) for name in sent)
        ]
        self.assertEqual(silent, [])


if __name__ == "__main__":
    unittest.main()
