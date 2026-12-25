import unittest
from pathlib import Path

from utils.cache.files import iter_project_files
from utils.tests.layout import below_tests, is_static_test_path

from . import PROJECT_ROOT


class TestTestFileNaming(unittest.TestCase):
    """
    Test-linter that enforces all Python files in the tests/
    directory and in the unit, integration, lint and external tests
    of a role to start with the 'test_' prefix or with a leading
    underscore (``_*.py``).

    The leading-underscore form is reserved for shared test
    infrastructure that lives next to the tests it backs (for
    example ``_scan.py`` / ``_validate.py`` in
    ``tests/integration/lookups/config/``). The underscore prefix
    keeps unittest discovery from picking these modules up as test
    cases while still allowing them to import the surrounding
    package's ``test_*.py`` files via relative imports.

    This guarantees consistent test naming and reliable
    test discovery.

    Files under ``tests/utils/`` are exempt because they hold shared
    test infrastructure (cached filesystem helpers, fixtures) rather
    than tests.
    """

    def test_all_python_files_use_test_prefix(self):
        invalid_files = []

        for path_str in iter_project_files(extensions=(".py",)):
            path = Path(path_str).relative_to(PROJECT_ROOT)
            rel = path.as_posix()
            if (
                is_static_test_path(rel)
                and below_tests(rel)[0] != "utils"
                and not path.name.startswith(("_", "test_"))
            ):
                invalid_files.append(rel)

        if invalid_files:
            self.fail(
                "The following Python files do not start with 'test_':\n"
                + "\n".join(f"- {p}" for p in invalid_files)
            )


if __name__ == "__main__":
    unittest.main()
