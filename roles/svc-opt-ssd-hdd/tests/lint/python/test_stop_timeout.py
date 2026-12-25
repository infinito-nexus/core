# covers: roles/svc-opt-ssd-hdd/tasks/main.yml roles/svc-opt-ssd-hdd/files/python/script.py roles/sys-service/** roles/*/templates/**
import importlib
import re
import unittest

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN, ROLE_FILE_VARS_MAIN

ROLES = PROJECT_ROOT / "roles"
START_PAUSES = importlib.import_module(
    "roles.svc-opt-ssd-hdd.files.python.script"
).START_PAUSES
UNIT = importlib.import_module(
    "roles.svc-bkp-volume-2-local.tests.unit.python.test_maintenance"
)
GRACE_PERIOD = re.compile(r"^\s+stop_grace_period: (\S+)$", re.MULTILINE)
SECONDS = {"s": 1, "m": 60, "min": 60}


def seconds(duration):
    """
    Args:
        duration: a number and its unit, as Compose or systemd write it.

    Returns:
        The duration in seconds.
    """
    number, unit = re.fullmatch(r"(\d+)([a-z]+)", duration).groups()
    return int(number) * SECONDS[unit]


def stop_timeouts(unit_vars):
    """
    Args:
        unit_vars: the variables a role hands to `sys-service`.

    Returns:
        The values of `TimeoutStopSec` in its unit.
    """
    return UNIT.unit_directives(
        UNIT.render_unit(UNIT.UNIT_TEMPLATE, unit_vars), "TimeoutStopSec"
    )


class TestStopTimeout(unittest.TestCase):
    def test_the_unit_is_not_killed_before_the_application_runs_again(self):
        [unit_vars] = [
            task["vars"]
            for task in load_yaml_any(
                str(ROLES / "svc-opt-ssd-hdd" / ROLE_FILE_TASKS_MAIN)
            )
            if task["include_role"]["name"] == "sys-service"
        ]
        grace_periods = [
            seconds(period)
            for path in iter_project_files(extensions=(".j2",))
            for period in GRACE_PERIOD.findall(read_text(path))
        ]
        self.assertTrue(grace_periods)
        [timeout] = stop_timeouts(unit_vars)
        self.assertGreater(seconds(timeout), max(grace_periods) + sum(START_PAUSES))

    def test_a_unit_that_sets_no_timeout_keeps_the_manager_default(self):
        defaults = load_yaml_any(str(ROLES / "sys-service" / ROLE_FILE_VARS_MAIN))
        name = "system_service_tpl_timeout_stop_sec"
        self.assertEqual(stop_timeouts({name: defaults[name]}), [])


if __name__ == "__main__":
    unittest.main()
