from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

from .._semaphore_fake import (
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
    return sorted(
        (str(path.relative_to(ROLE)), tuple(match.group(1).split(".")[1:]))
        for path in (ROLE / "tasks").rglob("*.yml")
        for match in REFERENCE.finditer(read_text(str(path)))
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
