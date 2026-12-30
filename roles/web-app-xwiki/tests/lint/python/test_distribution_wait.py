from __future__ import annotations

import re
import unittest
from typing import Any

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

MANAGER_OPS = PROJECT_ROOT / "roles/web-app-xwiki" / "tasks/02_manager_ops.yml"
WAIT_INCLUDE = "utils/distribution_ready.yml"
CONTENT_STEP = re.compile(r"^0[3-8]_[a-z_]+\.yml$")


def content_steps_before_wait(tasks: list[dict[str, Any]]) -> list[str]:
    """Return the content steps that run before the distribution wait.

    Args:
        tasks: the parsed task list of tasks/02_manager_ops.yml.

    Returns:
        Every 03..08 include placed ahead of the first wait; all of them
        when no wait exists.
    """
    names = [str(task.get("include_tasks") or "") for task in tasks]
    limit = names.index(WAIT_INCLUDE) if WAIT_INCLUDE in names else len(names)
    return [name for name in names[:limit] if CONTENT_STEP.match(name)]


class TestDistributionWait(unittest.TestCase):
    def setUp(self) -> None:
        self.tasks = load_yaml_str(read_text(str(MANAGER_OPS)))

    def test_every_content_step_waits_for_the_distribution_job(self) -> None:
        self.assertEqual(
            content_steps_before_wait(self.tasks),
            [],
            "the distribution job installs the flavor (XWikiPreferences, "
            "Main.WebHome, the rights pages) minutes after REST answers; a "
            "content step ahead of the wait reads them before they exist",
        )

    def test_negative_control_a_content_step_ahead_of_the_wait_is_caught(
        self,
    ) -> None:
        waits = [t for t in self.tasks if t.get("include_tasks") == WAIT_INCLUDE]
        moved = [t for t in self.tasks if t not in waits] + waits
        self.assertTrue(content_steps_before_wait(moved))


if __name__ == "__main__":
    unittest.main()
