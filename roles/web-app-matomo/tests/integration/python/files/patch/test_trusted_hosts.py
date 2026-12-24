import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-matomo/files/shell/patch/trusted_hosts.sh"
INSTALLED = """[database]
host = mariadb

[General]
salt = "s3cr&t"
trusted_hosts[] = "installer.local"

[Plugins]
Plugins[] = "Login"
"""
HOSTS = ["stats.example", "stats.onion", "stats.i2p", "matomo", "localhost:8080"]


class TestTrustedHosts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "config.ini.php"
        self.config.write_text(INSTALLED)

    def patch(self, domain):
        done = subprocess.run(
            ["sh", str(SCRIPT)],
            env={
                **os.environ,
                "CFG": str(self.config),
                "DOMAIN": domain,
                "SIBLINGS": "stats.onion stats.i2p",
                "SERVICE": "matomo",
                "LOCAL": "localhost:8080",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def lines(self):
        return self.config.read_text().splitlines()  # nocheck: cache-read tempdir

    def general(self):
        """Returns: hosts in their order and the other lines of [General]."""
        lines = self.lines()
        lines = lines[lines.index("[General]") + 1 : lines.index("[Plugins]")]
        hosts = [line.split('"')[1] for line in lines if "trusted_hosts[]" in line]
        return hosts, [line for line in lines if line and "trusted_hosts" not in line]

    def test_the_public_domain_comes_first_and_every_other_name_is_trusted_too(self):
        self.assertEqual(self.patch(HOSTS[0]), "PATCHED\n")
        hosts, rest = self.general()
        self.assertEqual(hosts[0], HOSTS[0])
        self.assertCountEqual(hosts, HOSTS)
        self.assertEqual(rest, ["enable_framed_pages = 1", 'salt = "s3cr&t"'])
        self.assertEqual(self.lines().count("[General]"), 1)

    def test_a_second_run_changes_nothing(self):
        self.patch(HOSTS[0])
        patched = self.lines()
        self.assertEqual(self.patch(HOSTS[0]), "")
        self.assertEqual(self.lines(), patched)

    def test_a_new_domain_takes_the_place_of_the_former_one(self):
        self.patch(HOSTS[0])
        self.assertEqual(self.patch(domain="new.example"), "PATCHED\n")
        hosts, _rest = self.general()
        self.assertEqual(hosts[0], "new.example")
        self.assertCountEqual(hosts, ["new.example", *HOSTS[1:]])

    def test_a_framing_choice_somebody_made_stays(self):
        self.config.write_text(
            INSTALLED.replace("[Plugins]", "enable_framed_pages = 0\n\n[Plugins]")
        )
        self.patch(HOSTS[0])
        self.assertIn("enable_framed_pages = 0", self.general()[1])
        self.assertNotIn("enable_framed_pages = 1", self.lines())


if __name__ == "__main__":
    unittest.main()
