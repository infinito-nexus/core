# covers: roles/sys-ctl-mtn-cert-renew/** utils/kubernetes/**
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE_DIR = PROJECT_ROOT / "roles/sys-ctl-mtn-cert-renew"


class TestShippedFiles(unittest.TestCase):
    def test_the_program_runs_with_the_shipped_files_alone(self) -> None:
        shared = load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))[
            "CERT_RENEW_SHARED_FILES"
        ]
        with tempfile.TemporaryDirectory() as scratch:
            shutil.copy(ROLE_DIR / "files/python/script.py", scratch)
            for name in shared:
                target = Path(scratch, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(PROJECT_ROOT / name, target)
            done = subprocess.run(
                [sys.executable, "-S", "-E", f"{scratch}/script.py", "--help"],
                cwd=scratch,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual("", done.stderr)
        self.assertEqual(0, done.returncode)


if __name__ == "__main__":
    unittest.main()
