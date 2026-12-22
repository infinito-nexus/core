from __future__ import annotations

import unittest
from pathlib import Path

from utils.cache import PROJECT_ROOT
from utils.cache.files import iter_project_files
from utils.cache.gitignore import is_path_gitignored, load_gitignore_patterns
from utils.tests.layout import below_tests


class TestTestFilesLocation(unittest.TestCase):
    """
    Test-linter that enforces every `test_*.py` file to live under the
    top-level `tests/` directory or under `roles/<role>/tests/`.

    Files matched by `.gitignore` are skipped via the SPOT helpers in
    :mod:`utils.cache.files`, so the lint works in environments where
    `.git/` is not mounted (e.g. the `make compose-exec` container).
    """

    def test_no_test_files_outside_tests_dir(self):
        root = PROJECT_ROOT
        patterns = load_gitignore_patterns(str(root))

        offenders: list[str] = []
        for path_str in iter_project_files(extensions=(".py",)):
            if Path(path_str).name.startswith("test_") is False:
                continue
            rel = Path(path_str).relative_to(root).as_posix()
            if below_tests(rel):
                continue
            if is_path_gitignored(rel, patterns):
                continue
            offenders.append(rel)

        if offenders:
            self.fail(
                "Found `test_*.py` files outside `tests/` and "
                "`roles/<role>/tests/`. Move the test of one role under "
                "`roles/<role>/tests/`, any other under `tests/` (or add them "
                "to `.gitignore` if they are not real tests):\n"
                + "\n".join(f"- {p}" for p in sorted(offenders))
            )


if __name__ == "__main__":
    unittest.main()
