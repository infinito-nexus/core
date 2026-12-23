from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

INSTALL = (
    PROJECT_ROOT / "roles/svc-ai-libretranslate-engine/tasks/utils/install_models.yml"
)
WAIT = "⏳ Wait until {{ application_id }} finished its own boot"
PREFETCH = "📥 Install the Argos models into {{ application_id }}"


class TestWaitPlacement(unittest.TestCase):
    def test_the_wait_runs_before_the_prefetch_and_outside_its_retries(self) -> None:
        tasks = load_yaml_any(str(INSTALL), default_if_missing=[])
        names = [task.get("name") for task in tasks]
        self.assertLess(names.index(WAIT), names.index(PREFETCH))
        self.assertNotIn(
            "health", tasks[names.index(PREFETCH)]["ansible.builtin.shell"]["cmd"]
        )


if __name__ == "__main__":
    unittest.main()
