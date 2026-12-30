from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import (
    ROLE_FILE_META_FORMS,
    ROLE_FILE_TASKS_MCP,
    ROLE_FILE_VARS_MAIN,
)

ROLE = PROJECT_ROOT / "roles/web-app-openclaw"
VARS = ROLE / ROLE_FILE_VARS_MAIN
TASKS = ROLE / ROLE_FILE_TASKS_MCP


class TestManagedConfigStatic(unittest.TestCase):
    def test_every_field_of_the_form_has_its_path_in_the_file(self) -> None:
        forms = load_yaml_any(str(ROLE / ROLE_FILE_META_FORMS), default_if_missing={})
        declared = load_yaml_any(str(VARS))["OPENCLAW_CONFIG_FORM_PATHS"]
        self.assertEqual(list(forms["config"]["fields"]), list(declared))

    def test_the_drift_is_reported_before_the_render(self) -> None:
        names = [task["name"] for task in load_yaml_any(str(TASKS))]
        read = next(i for i, name in enumerate(names) if "Read the managed" in name)
        report = next(i for i, name in enumerate(names) if "Report the managed" in name)
        render = next(
            i for i, name in enumerate(names) if "Render the OpenClaw" in name
        )
        self.assertLess(read, report)
        self.assertLess(report, render)


if __name__ == "__main__":
    unittest.main()
