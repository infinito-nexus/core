from __future__ import annotations

import os
import re
import unittest

from utils import PROJECT_ROOT
from utils.cache.files import iter_project_files_with_content


def definitions(name: str) -> list[str]:
    """
    Args:
        name: a variable name.

    Returns:
        ``path:line`` of every YAML key and Jinja ``set`` outside ``tests/``
        that defines *name*, the path relative to the project root.
    """
    pattern = re.compile(
        rf"^[ \t]*(?:-[ \t]+)?[\"']?{name}[\"']?[ \t]*:(?!\S)"
        rf"|\{{%-?\s*set\s+{name}\s*=",
        re.MULTILINE,
    )
    root = str(PROJECT_ROOT) + os.sep
    found = []
    for path, content in iter_project_files_with_content(
        extensions=(".yml", ".yaml", ".j2"), exclude_tests=True
    ):
        if name not in content:
            continue
        for match in pattern.finditer(content):
            line = content.count("\n", 0, match.start()) + 1
            found.append(f"{path.removeprefix(root)}:{line}")
    return found


class TestTorBackendHostDefinition(unittest.TestCase):
    def test_the_tor_backend_host_has_one_definition(self) -> None:
        found = definitions("NETWORK_TOR_HS_BACKEND_HOST")
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("group_vars/"), found)
        self.assertEqual(definitions("TOR_HS_BACKEND_HOST"), [])


if __name__ == "__main__":
    unittest.main()
