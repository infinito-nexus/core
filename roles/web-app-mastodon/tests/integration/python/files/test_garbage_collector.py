import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-mastodon/files/shell/garbage_collector.sh"
CONTAINER_STUB = Path(__file__).parent / "fixtures" / "container.sh"
DAYS = "MASTODON_GARBAGE_COLLECTOR_DAYS_"


class TestGarbageCollector(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        (Path(tmp.name) / "container").symlink_to(CONTAINER_STUB)
        self.log = Path(tmp.name) / "calls.log"
        self.env = {
            **os.environ,
            "PATH": f"{tmp.name}{os.pathsep}{os.environ['PATH']}",
            "GARBAGE_COLLECTOR_ADDRESS": "mastodon",
            "GARBAGE_COLLECTOR_APP_TIMEOUT": "600",
            f"{DAYS}ROUTINE": "14",
            f"{DAYS}PRESSURE": "2",
            "STUB_LOG": str(self.log),
            "STUB_RC": "0",
        }

    def collect(self, *mode, **env):
        return subprocess.run(
            ["bash", str(SCRIPT), *mode],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def test_every_mode_removes_media_older_than_its_own_age(self):
        for mode, days in (("routine", "14"), ("pressure", "2")):
            with self.subTest(mode=mode):
                self.log.unlink(missing_ok=True)
                self.assertEqual(self.collect(mode).returncode, 0)
                sent = self.log.read_text()  # nocheck: cache-read tempdir
                self.assertEqual(sent.splitlines()[-1], f"--days={days}")

    def test_an_age_that_would_empty_the_cache_removes_nothing(self):
        for days in ("0", "", "-1", "7 --all", "1.5"):
            with self.subTest(days=days):
                done = self.collect("routine", **{f"{DAYS}ROUTINE": days})
                self.assertNotEqual(done.returncode, 0)
                self.assertFalse(self.log.exists())

    def test_an_unknown_mode_removes_nothing(self):
        for mode in ([], ["emergency"]):
            with self.subTest(mode=mode):
                self.assertNotEqual(self.collect(*mode).returncode, 0)
                self.assertFalse(self.log.exists())

    def test_a_pass_that_ran_into_its_timeout_is_no_success(self):
        self.assertEqual(self.collect("routine", STUB_RC="124").returncode, 124)


if __name__ == "__main__":
    unittest.main()
