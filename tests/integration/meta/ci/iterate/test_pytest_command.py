from __future__ import annotations

import re
import subprocess
import sys
import unittest
from pathlib import Path

from cli.meta.ci.iterate.plan import PYTEST
from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text

_HELPER_IMPORT = re.compile(r"^from \._\w+ import ", re.MULTILINE)


def _unit_tests_with_a_helper() -> dict[str, str]:
    """
    Returns:
        Per role one of its unit tests that imports a helper beside it.
    """
    found: dict[str, str] = {}
    for path in iter_project_files(extensions=(".py",)):
        rel = Path(path).relative_to(PROJECT_ROOT)
        if rel.match("roles/*/tests/unit/python/test_*.py") and _HELPER_IMPORT.search(
            read_text(path)
        ):
            found[rel.parts[1]] = rel.as_posix()
    return found


class TestPytestCommand(unittest.TestCase):
    def test_the_printed_command_collects_tests_of_two_roles(self) -> None:
        tests = sorted(_unit_tests_with_a_helper().values())[:2]
        self.assertEqual(len(tests), 2)
        command = PYTEST.replace("python3", sys.executable)
        result = subprocess.run(
            ["bash", "-c", f"{command}--collect-only {' '.join(tests)}"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
