from __future__ import annotations

import re
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, iter_project_files_with_content

from .._semaphore_fake import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    FakeSemaphore,
    load_project,
    platform_spec,
    workspace_spec,
)

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
REFERENCE = re.compile(r"semaphore_workspace_applied((?:\.\w+)+)")


def references():
    """
    Returns:
        Every ``(task file, attribute path)`` the role's tasks read from
        ``semaphore_workspace_applied``.
    """
    tasks = ROLE / "tasks"
    return sorted(
        (str(Path(path).relative_to(ROLE)), tuple(match.group(1).split(".")[1:]))
        for path, text in iter_project_files_with_content(extensions=(".yml",))
        if Path(path).is_relative_to(tasks)
        for match in REFERENCE.finditer(text)
    )


def resolves(value, path):
    """
    Args:
        value: what ``apply_workspace`` returned.
        path: attribute names, outermost first.

    Returns:
        True when every name of ``path`` is a key of the dict before it.
    """
    for name in path:
        if not isinstance(value, dict) or name not in value:
            return False
        value = value[name]
    return True


class WorkspaceAppliedKeysTests(unittest.TestCase):
    def setUp(self):
        mod = load_project()
        api = FakeSemaphore(mod.ApiError)
        mod.converge(api, platform_spec(), lambda seconds: None)
        _, self.applied = mod.run_workspace(api, workspace_spec(), lambda seconds: None)

    def test_every_key_the_tasks_read_is_one_apply_returns(self):
        found = references()

        self.assertTrue(found)
        for task, path in found:
            with self.subTest(task=task, path=".".join(path)):
                self.assertTrue(resolves(self.applied, path))


if __name__ == "__main__":
    unittest.main()
