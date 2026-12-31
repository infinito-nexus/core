# covers: roles/svc-bkp-kubernetes-2-local/** utils/__init__.py utils/kubernetes/** utils/recovery/**
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, iter_project_files
from utils.cache.yaml import load_yaml_any
from utils.kubernetes.backup.programs import PROGRAMS, STATEMENTS
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE_DIR = PROJECT_ROOT / "roles/svc-bkp-kubernetes-2-local"
PYTHON = "roles/svc-bkp-kubernetes-2-local/files/python"


class TestShippedFiles(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        shutil.copy(PROJECT_ROOT / PYTHON / "script.py", self.folder)
        shared = load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))
        self.shared = shared["BKP_KUBERNETES_2_LOCAL_SHARED_FILES"]
        for name in self.shared:
            target = self.folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(PROJECT_ROOT / name, target)

    def test_both_programs_run_with_the_shipped_files_alone(self) -> None:
        for program in ("script.py", f"{PYTHON}/recover.py"):
            with self.subTest(program=program):
                done = subprocess.run(
                    [sys.executable, "-S", "-E", str(self.folder / program), "--help"],
                    cwd=self.folder,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual("", done.stderr)
                self.assertEqual(0, done.returncode)

    def test_every_program_and_statement_of_a_pod_is_shipped(self) -> None:
        for folder, extension in ((PROGRAMS, ".sh"), (STATEMENTS, ".sql")):
            below = f"{folder.relative_to(PROJECT_ROOT)}/**"
            needed = {
                str(Path(path).relative_to(PROJECT_ROOT))
                for path in iter_project_files(extensions=(extension,), globs=(below,))
            }
            with self.subTest(extension):
                self.assertTrue(needed)
                self.assertEqual(needed - {*self.shared}, set())


if __name__ == "__main__":
    unittest.main()
