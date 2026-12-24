import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-matrix/files/flavor/ansible/runner/hostpin.sh"
HEADER = "Iface\tDestination\tGateway \tFlags\n"
SUBNET = "eth0\t0000FEA9\t00000000\t0001\n"
DEFAULT = "eth0\t00000000\t010B1EAC\t0003\n"
HOST = "auth.onion"
HOSTS = "127.0.0.1\tlocalhost\n172.30.11.9\tmatrix-mdad\n10.0.0.7\tmy-auth.onion\n"


class TestHostpin(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.route = Path(tmp.name) / "route"
        self.hosts = Path(tmp.name) / "hosts"
        self.script = read_text(str(SCRIPT))
        for path, target in (
            ("/proc/net/route", self.route),
            ("/etc/hosts", self.hosts),
        ):
            self.assertIn(path, self.script)
            self.script = self.script.replace(path, str(target))

    def pin(self, route, host):
        self.route.write_text(route)
        done = subprocess.run(
            ["bash", "-c", self.script],
            env={**os.environ, "MATRIX_OIDC_ONION_HOST": host},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return self.hosts.read_text()  # nocheck: cache-read tempdir

    def test_the_sign_in_host_points_at_the_node_and_replaces_its_former_pin(self):
        self.hosts.write_text(f"{HOSTS}172.17.0.1\t{HOST}\n")
        pinned = f"{HOSTS}172.30.11.1\t{HOST}\n"
        self.assertEqual(self.pin(HEADER + SUBNET + DEFAULT, HOST), pinned)
        self.assertEqual(self.pin(HEADER + SUBNET + DEFAULT, HOST), pinned)

    def test_the_hosts_stay_as_they_are_when_there_is_nothing_to_pin(self):
        self.hosts.write_text(HOSTS)
        self.assertEqual(self.pin(HEADER + DEFAULT, host=""), HOSTS)
        self.assertEqual(self.pin(HEADER + SUBNET, HOST), HOSTS)


if __name__ == "__main__":
    unittest.main()
