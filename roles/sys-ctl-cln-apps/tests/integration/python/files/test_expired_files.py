from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.roles.garbage_collector import script_contract_findings

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-cln-apps/files/shell/expired_files.sh"
FAKE_CONTAINER = Path(__file__).parent / "fixtures" / "exec_here.sh"
DAY = 86400


class TestExpiredFiles(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.logs = self.root / "logs"
        (self.root / "bin").mkdir()
        (self.root / "bin" / "container").symlink_to(FAKE_CONTAINER)

    def file(self, name: str, age_days: float) -> Path:
        path = self.logs / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
        stamp = time.time() - age_days * DAY
        os.utime(path, (stamp, stamp))
        return path

    def run_script(
        self, mode: str = "routine", *, paths: str = "", **extra: str
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["/bin/bash", str(SCRIPT), mode],
            env={
                "PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "GARBAGE_COLLECTOR_ADDRESS": "app",
                "GARBAGE_COLLECTOR_APP_TIMEOUT": "30",
                "GARBAGE_COLLECTOR_DAYS": "90",
                "GARBAGE_COLLECTOR_PATHS": paths or f"{self.logs}/app.log*",
                **extra,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def test_the_script_honours_the_contract(self) -> None:
        self.assertEqual(script_contract_findings(SCRIPT), [])

    def test_only_files_past_the_age_are_removed_in_both_modes(self) -> None:
        for mode in ("routine", "pressure"):
            with self.subTest(mode=mode):
                old = self.file("app.log.old", 90.1)
                young = self.file("app.log", 89.9)
                result = self.run_script(mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(old.exists())
                self.assertTrue(young.exists())
                self.assertIn("app.log.old", result.stdout)

    def test_every_other_file_stays(self) -> None:
        kept = [self.file("other.log", 200), self.file("sub/app.log", 200)]
        target = self.file("target", 200)
        link = self.logs / "app.log"
        link.symlink_to(target)
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(all(path.exists() for path in [*kept, target, link]))

    def test_a_missing_folder_does_not_stop_the_next_path(self) -> None:
        old = self.file("app.log", 200)
        result = self.run_script(paths=f"{self.root}/gone/a.log {self.logs}/app.log")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(old.exists())

    def test_a_wrong_call_removes_nothing(self) -> None:
        old = self.file("app.log", 200)
        for case in (
            {"mode": "purge"},
            {"GARBAGE_COLLECTOR_DAYS": "0"},
            {"GARBAGE_COLLECTOR_DAYS": "1.5"},
            {"paths": f"{self.logs}/app.log {self.logs}/*"},
            {"paths": f"{self.root}/*/app.log"},
            {"paths": "logs/app.log"},
        ):
            with self.subTest(case=case):
                self.assertEqual(self.run_script(**case).returncode, 64)
                self.assertTrue(old.exists())

    def test_an_unreachable_container_fails_the_run(self) -> None:
        self.file("app.log", 200)
        self.assertNotEqual(self.run_script(FAKE_EXEC_FAIL="1").returncode, 0)


if __name__ == "__main__":
    unittest.main()
