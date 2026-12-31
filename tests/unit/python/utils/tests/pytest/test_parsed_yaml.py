# covers: utils/tests/pytest/parsed_yaml.py
"""The processes of one pytest run share a private folder that ends with it."""

from __future__ import annotations

import os
import stat
import types
import unittest
import unittest.mock
from pathlib import Path

from utils.cache.parsed import FOLDER
from utils.tests.pytest import parsed_yaml


class TestParsedYaml(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(unittest.mock.patch.dict(os.environ))
        os.environ.pop(FOLDER, None)
        self.cleanups: list = []
        self.config = types.SimpleNamespace(add_cleanup=self.cleanups.append)

    def configure(self) -> Path:
        parsed_yaml.pytest_configure(self.config)
        return Path(os.environ[FOLDER])

    def finish(self) -> None:
        while self.cleanups:
            self.cleanups.pop()()

    def test_the_folder_is_private_and_goes_with_the_run(self) -> None:
        folder = self.configure()
        self.assertEqual(0o700, stat.S_IMODE(folder.stat().st_mode))
        self.finish()
        self.assertFalse(folder.exists())
        self.assertNotIn(FOLDER, os.environ)

    def test_a_worker_keeps_the_folder_of_its_controller(self) -> None:
        os.environ[FOLDER] = "/of/the/controller"
        self.config.workerinput = {}
        self.assertEqual(Path("/of/the/controller"), self.configure())
        self.assertEqual([], self.cleanups)


if __name__ == "__main__":
    unittest.main()
