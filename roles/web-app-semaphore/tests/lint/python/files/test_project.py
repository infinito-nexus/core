from __future__ import annotations

import importlib
import unittest

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_unit = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.test_project"
)
ROLE = _unit.ROLE
schedule_environment_findings = _unit.schedule_environment_findings


class ExportScheduleTests(unittest.TestCase):
    def test_the_deploy_hands_them_the_export_variables_and_the_export_runner(self):
        variables = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
        self.assertEqual(
            schedule_environment_findings(variables["SEMAPHORE_EXPORT_VARIABLES"], []),
            [],
        )


if __name__ == "__main__":
    unittest.main()
