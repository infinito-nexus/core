import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-bluesky/files/shell/heal_sso_proxy_cfg.sh"
CONTAINER_STUB = Path(__file__).parent / "fixtures" / "container.sh"
CONTAINER = "bluesky-sso-proxy"


class TestHealSsoProxyCfg(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (bin_dir / "container").symlink_to(CONTAINER_STUB)
        self.log = root / "calls.log"
        self.log.touch()
        self.cfg = root / "sso proxy" / "oauth2.cfg"
        self.cfg.parent.mkdir()
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "SSO_PROXY_CFG_PATH": str(self.cfg),
            "SSO_PROXY_CONTAINER": CONTAINER,
            "STUB_LOG": str(self.log),
            "STUB_EXISTING": CONTAINER,
            "STUB_STOP_RC": "0",
        }

    def heal(self, **env):
        return subprocess.run(
            ["bash", str(SCRIPT)],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def calls(self):
        text = self.log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        return text.splitlines()

    def leave_directory(self):
        self.cfg.mkdir()
        (self.cfg / "leftover").write_text("x", encoding="utf-8")

    def test_a_directory_goes_only_after_the_container_that_mounts_it_stopped(self):
        self.leave_directory()
        done = self.heal()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.calls(), ["inspect", f"stop {CONTAINER}, directory there"]
        )
        self.assertFalse(self.cfg.exists())

    def test_a_written_cfg_file_and_its_running_container_are_left_alone(self):
        self.cfg.write_text("cookie_secret", encoding="utf-8")
        done = self.heal()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(self.cfg.is_file())
        self.assertEqual(self.calls(), [])

    def test_a_directory_goes_when_no_container_mounts_it(self):
        self.leave_directory()
        done = self.heal(STUB_EXISTING="another-container")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls(), ["inspect"])
        self.assertFalse(self.cfg.exists())

    def test_a_container_that_does_not_stop_keeps_its_mount(self):
        self.leave_directory()
        self.assertNotEqual(self.heal(STUB_STOP_RC="1").returncode, 0)
        self.assertTrue((self.cfg / "leftover").is_file())


if __name__ == "__main__":
    unittest.main()
