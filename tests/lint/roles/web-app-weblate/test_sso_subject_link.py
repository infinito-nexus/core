from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles" / "web-app-weblate"


class WeblateSubjectLinkTests(unittest.TestCase):
    def setUp(self):
        self.core = load_yaml_any(str(ROLE / "tasks" / "00_core.yml"))

    def test_the_override_is_staged_before_the_first_compose_up(self):
        stack = next(
            i
            for i, task in enumerate(self.core)
            if task.get("include_role", {}).get("name") == "svc-stack"
        )
        stage = next(
            i
            for i, task in enumerate(self.core)
            if any(
                template["src"].endswith("files/python/settings_override.py') }}")
                for template in task.get("vars", {}).get("role_templates", [])
            )
        )
        flush = next(
            i
            for i, task in enumerate(self.core)
            if task.get("meta") == "flush_handlers"
        )
        self.assertLess(stack, stage)
        self.assertLess(stage, flush)


if __name__ == "__main__":
    unittest.main()
