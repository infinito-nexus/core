import importlib
import shutil
import tempfile
import unittest
from pathlib import Path

from cli.contributing.changelog.extract.entry import CONFIG, insert, lint
from utils.cache.files import PROJECT_ROOT

_unit = importlib.import_module(
    "tests.unit.python.cli.contributing.changelog.extract.test_entry"
)
CHANGELOG = _unit.CHANGELOG
ENTRY = _unit.ENTRY


class TestLint(unittest.TestCase):
    @unittest.skipUnless(
        shutil.which("markdownlint-cli2"), "markdownlint-cli2 not installed"
    )
    def test_the_repository_rules_judge_the_scratch_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp)
            target = scratch / "CHANGELOG.md"
            target.write_text(insert(CHANGELOG, ENTRY), encoding="utf-8")
            self.assertEqual(lint(scratch, PROJECT_ROOT / CONFIG).returncode, 0)
            target.write_text("# Changelog\n* star bullet\n", encoding="utf-8")
            self.assertNotEqual(lint(scratch, PROJECT_ROOT / CONFIG).returncode, 0)


if __name__ == "__main__":
    unittest.main()
