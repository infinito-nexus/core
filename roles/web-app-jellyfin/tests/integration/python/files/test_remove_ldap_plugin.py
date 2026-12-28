import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-jellyfin/files/shell/remove-ldap-plugin.sh"
CONTAINER = Path(__file__).parent / "fixtures" / "container.sh"
RESTART = "restart"


class TestRemoveLdapPlugin(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plugins = self.root / "config" / "plugins"
        self.settings = self.plugins / "configurations" / "LDAP-Auth.xml"
        self.other = self.plugins / "SSO Authentication_4.0.0.4" / "SSO-Auth.dll"
        self.other.parent.mkdir(parents=True)
        self.other.touch()
        (self.root / "bin").mkdir()
        (self.root / "bin" / "container").symlink_to(CONTAINER)

    def _install(self) -> None:
        self.settings.parent.mkdir()
        self.settings.touch()
        for version in ("22.0.0.0", "23.0.0.0"):
            plugin = self.plugins / f"LDAP Authentication_{version}" / "LDAP-Auth.dll"
            plugin.parent.mkdir()
            plugin.touch()

    def _step(self, step: str) -> str:
        done = subprocess.run(
            ["bash", str(SCRIPT)],
            capture_output=True,
            text=True,
            env={
                "PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(self.root),
                "STUB_CONFIG": str(self.root / "config"),
                "STUB_CONTAINER_TMP": str(self.root),
                "JELLYFIN_CT": "jellyfin",
                "JELLYFIN_REMOVAL_STEP": step,
            },
            timeout=60,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(self.other.exists())
        return done.stdout.strip()

    def test_a_server_without_the_plugin_needs_no_restart(self) -> None:
        self.assertEqual(self._step("unload"), "")

    def test_the_unload_leaves_nothing_a_restart_could_load(self) -> None:
        self._install()
        self.assertEqual(self._step("unload"), RESTART)
        files = [
            path
            for path in self.plugins.rglob("*")  # nocheck: project-walk tempdir
            if path.is_file()
        ]
        self.assertEqual(files, [self.other])

    def test_a_deploy_that_stopped_before_the_restart_is_asked_for_it_again(
        self,
    ) -> None:
        self._install()
        self._step("unload")
        self.assertEqual(self._step("unload"), RESTART)

    def test_after_the_restart_nothing_is_left_and_no_further_one_is_asked_for(
        self,
    ) -> None:
        self._install()
        self._step("unload")
        self.settings.touch()
        self._step("finish")
        left = list(self.plugins.rglob("LDAP*"))  # nocheck: project-walk tempdir
        self.assertEqual(left, [])
        self.assertEqual(self._step("unload"), "")


if __name__ == "__main__":
    unittest.main()
