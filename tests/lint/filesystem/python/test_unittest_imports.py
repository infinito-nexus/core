import unittest
from pathlib import Path

from utils.cache.files import iter_project_files_with_content
from utils.tests.layout import is_static_test_path

from . import PROJECT_ROOT


class TestUnittestImports(unittest.TestCase):
    def test_all_test_files_import_unittest(self):  # nocheck: test.text-presence -- policy lint over every test file of the tree  # fmt: skip
        missing = []

        for filepath, content in iter_project_files_with_content(extensions=(".py",)):
            rel = Path(filepath).relative_to(PROJECT_ROOT)
            if not rel.name.startswith("test_") or not is_static_test_path(
                rel.as_posix()
            ):
                continue

            if (
                "import unittest" not in content
                and "from unittest import" not in content
            ):
                missing.append(rel.as_posix())

        if missing:
            self.fail(
                "The following test files do not import unittest:\n"
                + "\n".join(f"- {path}" for path in missing)
            )


if __name__ == "__main__":
    unittest.main()
