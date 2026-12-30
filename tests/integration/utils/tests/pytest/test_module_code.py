# covers: utils/tests/pytest/module_code.py utils/tests/startup/sitecustomize.py
"""An interpreter a test run starts compiles the source in a zip file once."""

from __future__ import annotations

import os
import subprocess
import sys
import types
import unittest
import unittest.mock
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.tests.pytest import module_code


class TestModuleCode(unittest.TestCase):
    def test_the_second_interpreter_adds_no_code_and_names_its_own_file(self) -> None:
        self.enterContext(unittest.mock.patch.dict(os.environ))
        config = types.SimpleNamespace(add_cleanup=self.addCleanup)
        module_code.pytest_configure(config)
        folder = Path(os.environ[module_code.FOLDER])
        base = Path(self.enterContext(TemporaryDirectory()))
        for task in ("first", "second"):
            archive = base / f"{task}.zip"
            with zipfile.ZipFile(archive, "w") as packed:
                packed.writestr("__main__.py", "import part\npart.name()\n")
                packed.writestr(
                    "part.py", "def name():\n    print(name.__code__.co_filename)\n"
                )
            done = subprocess.run(
                [sys.executable, str(archive)],
                capture_output=True,
                text=True,
                check=False,
            )
            with self.subTest(task=task):
                self.assertEqual(f"{archive}/part.py\n", done.stdout, done.stderr)
                self.assertEqual(2, len(list(folder.iterdir())))


if __name__ == "__main__":
    unittest.main()
