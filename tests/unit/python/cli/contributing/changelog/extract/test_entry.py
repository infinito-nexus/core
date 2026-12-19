# covers: cli/contributing/changelog/extract/entry.py
import unittest
import unittest.mock as mock

from cli.contributing.changelog.extract.entry import insert, linter

CHANGELOG = "# Changelog\n\n## [1.0.0] - 2026-01-01\n\n- Old\n"
ENTRY = "# Changelog\n\n## [1.1.0] - 2026-02-01\n\nAdded:\n\n- New\n"


class TestInsert(unittest.TestCase):
    def test_the_entry_goes_before_the_newest_release(self) -> None:
        self.assertEqual(
            insert(CHANGELOG, ENTRY),
            "# Changelog\n\n## [1.1.0] - 2026-02-01\n\nAdded:\n\n- New\n\n"
            "## [1.0.0] - 2026-01-01\n\n- Old\n",
        )

    def test_an_entry_without_a_release_header_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            insert(CHANGELOG, "Added:\n\n- New\n")


class TestLint(unittest.TestCase):
    def test_nothing_is_installed_when_no_linter_exists(self) -> None:
        with (
            mock.patch("shutil.which", return_value=None),
            self.assertRaises(FileNotFoundError),
        ):
            linter()


if __name__ == "__main__":
    unittest.main()
