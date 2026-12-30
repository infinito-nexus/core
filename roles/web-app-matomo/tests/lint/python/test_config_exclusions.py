from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TASKS = PROJECT_ROOT / "roles" / "web-app-matomo" / "tasks" / "07_config.yml"


class TestExclusionsKeepAdminEntries(unittest.TestCase):
    def test_the_stored_lists_are_read_before_they_are_written(self):
        stdins = [
            task.get("ansible.builtin.shell", {}).get("stdin", "")
            for task in load_yaml_any(str(TASKS), default_if_missing=[])
        ]
        read = next(
            index
            for index, stdin in enumerate(stdins)
            if "'SitesManager.' ~ item" in stdin
        )
        self.assertLess(
            read,
            min(
                index
                for index, stdin in enumerate(stdins)
                if "SitesManager.setGlobalExcluded" in stdin
            ),
        )


if __name__ == "__main__":
    unittest.main()
