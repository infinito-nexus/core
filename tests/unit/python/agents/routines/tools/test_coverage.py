# covers: agents/routines/tools/** tests/integration/agents/routines/tools/test_fetch.py tests/unit/python/agents/routines/tools/**
from __future__ import annotations

import unittest
from pathlib import Path

from agents.routines import tools
from utils.cache.files import PROJECT_ROOT

TOOLS = Path(tools.__file__).parent
TESTS = Path(__file__).parent
INTEGRATION_TESTS = PROJECT_ROOT / "tests/integration/agents/routines/tools"


def untested(tool_dir: Path, *test_dirs: Path) -> list[str]:
    """Return every tool module without a ``test_<module>.py``.

    Args:
        tool_dir: the directory of tool modules.
        test_dirs: the directories of their tests.
    """
    return [
        path.name
        for path in sorted(tool_dir.glob("*.py"))
        if path.name != "__init__.py"
        and not any(
            (test_dir / f"test_{path.name}").is_file() for test_dir in test_dirs
        )
    ]


class TestToolCoverage(unittest.TestCase):
    def test_every_tool_has_a_test(self) -> None:
        self.assertEqual(untested(TOOLS, TESTS, INTEGRATION_TESTS), [])

    def test_a_tool_without_a_test_is_named(self) -> None:
        self.assertIn("retry.py", untested(TOOLS, TOOLS))


if __name__ == "__main__":
    unittest.main()
