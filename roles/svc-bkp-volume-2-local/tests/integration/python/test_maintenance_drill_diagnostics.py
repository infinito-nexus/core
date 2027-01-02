import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

DRILL = (
    Path(PROJECT_ROOT)
    / "roles/svc-bkp-volume-2-local/tests/e2e/cli/verify/maintenance.sh"
)
FAKES = Path(__file__).resolve().parent / "fixtures" / "maintenance_drill"


class MaintenanceDrillDiagnosticsTest(unittest.TestCase):
    def run_drill(self, drop):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp)
            for source in FAKES.glob("*.sh"):
                script = fake / source.stem
                shutil.copyfile(source, script)
                script.chmod(0o755)
            signal = fake / "signal.json"
            signal.write_text(
                '{"applications": [], "started": "2026-12-12T00:00:00+00:00", '
                '"until": "2026-12-12T00:10:00+00:00"}\n',
                encoding="utf-8",
            )
            env = {
                **os.environ,
                "PATH": f"{fake}:{os.environ['PATH']}",
                "FAKE_DIR": tmp,
                "FAKE_DROP": drop,
                "BKP_TEST_SERVICE": "backup.service",
                "BKP_TEST_HEALTH_TIMEOUT": "30",
                "BKP_TEST_LOCK_TIMEOUT": "30",
                "BKP_TEST_MAINTENANCE_BIN": str(fake / "active-bin"),
                "BKP_TEST_MAINTENANCE_FILE": str(signal),
                "BKP_TEST_STOPPING": "web-app-stalwart",
                "BKP_TEST_STOPPING_PROJECTS": "stalwart",
            }
            return subprocess.run(
                ["bash", str(DRILL)],
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )

    def test_a_project_down_without_the_signal_fails_and_explains_itself(self):
        done = self.run_drill("yes")
        out = done.stdout
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(
            "FAIL: project stalwart is down while the signal does not list web-app-stalwart",
            out,
        )
        self.assertIn("Result=exit-code", out)
        self.assertIn('"until": "2026-12-12T00:10:00+00:00"', out)
        self.assertIn("Hard restart compose services", out)
        self.assertIn("CalledProcessError", out)
        self.assertIn("stalwart_webmail exited Exited (1)", out)

    def test_the_journal_is_filtered_to_restart_and_failure_lines(self):
        self.assertNotIn("unrelated line", self.run_drill("yes").stdout)

    def test_negative_control_a_run_that_keeps_every_project_up_prints_no_diagnostics(
        self,
    ):
        done = self.run_drill("no")
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertNotIn("diagnostics:", done.stdout)


if __name__ == "__main__":
    unittest.main()
