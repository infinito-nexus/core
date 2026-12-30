# covers: utils/tests/pytest/module_code.py
"""The interpreters a run starts share a private folder that ends with it."""

from __future__ import annotations

import os
import stat
import types
import unittest
import unittest.mock
from pathlib import Path

from utils.tests.pytest import module_code


class TestModuleCode(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(
            unittest.mock.patch.dict(os.environ, {"PYTHONPATH": "/of/the/caller"})
        )
        os.environ.pop(module_code.FOLDER, None)
        self.cleanups: list = []
        self.config = types.SimpleNamespace(add_cleanup=self.cleanups.append)

    def configure(self) -> Path:
        module_code.pytest_configure(self.config)
        return Path(os.environ[module_code.FOLDER])

    def finish(self) -> None:
        while self.cleanups:
            self.cleanups.pop()()

    def test_the_folder_is_private_and_goes_with_the_run(self) -> None:
        folder = self.configure()
        self.assertEqual(0o700, stat.S_IMODE(folder.stat().st_mode))
        self.assertEqual(
            f"{module_code.STARTUP}{os.pathsep}/of/the/caller", os.environ["PYTHONPATH"]
        )
        self.finish()
        self.assertFalse(folder.exists())
        self.assertNotIn(module_code.FOLDER, os.environ)
        self.assertEqual("/of/the/caller", os.environ["PYTHONPATH"])

    def test_a_worker_changes_nothing(self) -> None:
        os.environ[module_code.FOLDER] = "/of/the/controller"
        self.config.workerinput = {}
        self.assertEqual(Path("/of/the/controller"), self.configure())
        self.assertEqual("/of/the/caller", os.environ["PYTHONPATH"])
        self.assertEqual([], self.cleanups)


if __name__ == "__main__":
    unittest.main()
