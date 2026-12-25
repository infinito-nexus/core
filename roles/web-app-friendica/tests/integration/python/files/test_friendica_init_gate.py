import fcntl
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-friendica/files/shell/friendica-init-gate.sh"
STUBS = Path(__file__).parent / "fixtures"
COMMAND = ["apache2", "--flag with space"]
STARTED = "start <apache2> <--flag with space>"


class TestFriendicaInitGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.app = root / "html"
        self.app.mkdir()
        self.version = self.app / "VERSION"
        self.config = self.app / "local.config.php"
        self.log = root / "calls.log"
        self.log.touch()
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (bin_dir / "sleep").symlink_to(STUBS / "sleep.sh")
        self.script = read_text(str(SCRIPT))
        self.move("/var/www/html", self.app)
        self.move("/entrypoint.sh", STUBS / "entrypoint.sh")
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "FRIENDICA_CONFIG_FILE": str(self.config),
            "STUB_LOG": str(self.log),
            "STUB_ARRIVALS": "",
            "STUB_PATIENCE": "4",
        }

    def move(self, path, target):
        self.assertIn(path, self.script)
        self.script = self.script.replace(path, str(target))

    def boot(self, **env):
        self.log.write_text("", encoding="utf-8")
        return subprocess.run(
            ["sh", "-c", self.script, "gate", *COMMAND],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def calls(self):
        text = self.log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        return text.splitlines()

    def test_the_installing_task_starts_at_once_on_an_empty_volume(self):
        for slot in ("1", "", "{{.Task.Slot}}"):
            with self.subTest(slot=slot):
                self.assertEqual(self.boot(TASK_SLOT=slot).returncode, 0)
                self.assertEqual(self.calls(), [STARTED])

    def test_a_further_task_waits_for_the_files_and_the_configuration(self):
        done = self.boot(TASK_SLOT="2", STUB_ARRIVALS=f"{self.version}:{self.config}")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls(), ["wait", "wait", STARTED])

    def test_a_further_task_does_not_start_while_an_upgrade_holds_the_lock(self):
        self.version.touch()
        self.config.touch()
        with (self.app / "friendica-init-sync.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.boot(TASK_SLOT="2")
            self.assertEqual(self.calls(), ["wait"] * 4)
        self.assertEqual(self.boot(TASK_SLOT="2").returncode, 0)
        self.assertEqual(self.calls(), [STARTED])

    def test_a_further_task_that_does_not_know_its_configuration_stays_down(self):
        self.version.touch()
        del self.env["FRIENDICA_CONFIG_FILE"]
        self.assertNotEqual(self.boot(TASK_SLOT="2").returncode, 0)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
