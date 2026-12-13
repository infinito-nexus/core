from __future__ import annotations

import importlib
import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

covered = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.test_runner_scripts"
).covered

ROLE_DIR = PROJECT_ROOT / "roles" / "web-app-semaphore"
REPOSITORY = ROLE_DIR / "files" / "shell" / "repository"
CALLED = re.compile(r"\$\{here\}/\.\./\.\./(python/[A-Za-z0-9_]+\.py)")


def uncovered_calls(globs: list[str]) -> list[str]:
    """Args:
    globs: ``SEMAPHORE_RUNNER_SOURCE_GLOBS``.

    Returns:
        Every python file a repository script calls that no glob matches.
    """
    matched = covered(globs)
    return [
        f"{script.name} calls {target}"
        for script in sorted(REPOSITORY.glob("*.sh"))
        for target in CALLED.findall(read_text(str(script)))
        if target not in matched
    ]


class TestRunnerSourcesDigest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        variables = load_yaml_str(read_text(str(ROLE_DIR / ROLE_FILE_VARS_MAIN)))
        cls.globs = variables["SEMAPHORE_RUNNER_SOURCE_GLOBS"]

    def test_every_called_python_file_feeds_the_runner_digest(self) -> None:
        self.assertEqual(uncovered_calls(self.globs), [])

    def test_negative_control_the_shell_glob_alone_misses_the_python_files(  # nocheck: test.text-presence -- runs uncovered_calls on a planted glob list
        self,
    ) -> None:
        self.assertTrue(uncovered_calls(["shell/repository/*"]))


if __name__ == "__main__":
    unittest.main()
