# covers: roles/web-app-jitsi/files/shell/pod/** roles/web-app-jitsi/tests/integration/python/fixtures/**
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

TOOLS = PROJECT_ROOT / "roles/web-app-jitsi/files/shell/pod"
FIXTURES = Path(__file__).with_name("fixtures")
SIGN_IN = "saslauthd ldap_servers: template"


class TestPodStart(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "run").mkdir()
        (self.root / "tools").mkdir()
        for source in TOOLS.iterdir():
            text = read_text(str(source))
            for folder in ("etc", "run", "defaults"):
                text = text.replace(f" /{folder}/", f" {self.root}/{folder}/")
                text = text.replace(f'"/{folder}/', f'"{self.root}/{folder}/')
                text = text.replace(f">/{folder}/", f">{self.root}/{folder}/")
            tool = self.root / "tools" / source.name
            tool.write_text(text)
            tool.chmod(0o755)
        (self.root / "defaults").mkdir()
        (self.root / "defaults/saslauthd.conf").write_text("ldap_servers: template\n")
        self._stand_in("bin/chown", "fails")
        self._stand_in("bin/tpl", "tpl")
        self._stand_in("bin/saslauthd", "saslauthd")
        self._stand_in("etc/cont-init.d/01-set-timezone", "fails")
        self._stand_in("etc/cont-init.d/10-config", "config")
        self._stand_in("etc/services.d/70-register-setup/run", "accounts")
        for service in ("50-prosody", "jicofo"):
            self._stand_in(f"etc/services.d/{service}/run", "service")
            self._stand_in(f"etc/services.d/{service}/server", "server")

    def _stand_in(self, path: str, fixture: str) -> None:
        """
        Args:
            path: a program of the image, from its root.
            fixture: the name of the script that runs in its place.
        """
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.symlink_to(FIXTURES / f"{fixture}.sh")

    def _start(
        self, auth_type: str, *services: str, **environment: str
    ) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryFile("w+") as output:
            done = subprocess.run(
                [str(self.root / "tools/start.sh"), *services],
                stdout=output,
                stderr=output,
                text=True,
                check=False,
                timeout=30,
                env={
                    "PATH": f"{self.root}/bin:{os.environ['PATH']}",
                    "AUTH_TYPE": auth_type,
                    "SEEN": str(self.root / "seen"),
                    "CONFIG_ENDS": "0",
                    "SASLAUTHD_ENDS": "0",
                    "SERVER_RUNS": "0.5",
                    "SERVER_ENDS": "0",
                    **environment,
                },
            )
            output.seek(0)
            done.stderr = output.read()
        return done

    def _seen(self) -> list[str]:
        seen = self.root / "seen"
        if not seen.exists():
            return []
        lines = seen.read_text()  # nocheck: cache-read  the started programs write it
        return sorted(lines.splitlines())

    def test_a_script_that_ends_by_changing_owners_does_not_stop_the_start(
        self,
    ) -> None:
        done = self._start("internal", "50-prosody", "70-register-setup")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self._seen(), ["accounts", "config"])

    def test_a_failed_config_script_ends_the_pod_before_any_service(self) -> None:
        done = self._start(
            "internal", "50-prosody", "70-register-setup", CONFIG_ENDS="3"
        )
        self.assertEqual(done.returncode, 3, done.stderr)
        self.assertEqual(self._seen(), [])

    def test_the_pod_ends_with_its_main_service(self) -> None:
        done = self._start("internal", "50-prosody", SERVER_ENDS="7")
        self.assertEqual(done.returncode, 7, done.stderr)

    def test_only_prosody_with_ldap_starts_the_sign_in_service(self) -> None:
        self._start("internal", "50-prosody")
        self._start("ldap", "jicofo")
        self.assertEqual({*self._seen()}, {"config"})
        self._start("ldap", "50-prosody")
        self.assertEqual({*self._seen()}, {"config", SIGN_IN})
        mode = (self.root / "run/saslauthd.conf").stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_the_sign_in_service_is_started_again_when_it_ends(self) -> None:
        done = self._start("ldap", "50-prosody", SASLAUTHD_ENDS="1", SERVER_RUNS="2.5")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertGreaterEqual(self._seen().count(SIGN_IN), 2)


if __name__ == "__main__":
    unittest.main()
