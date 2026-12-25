import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-matrix/files/flavor/ansible/registry_proxy.sh"
STUBS = Path(__file__).parent / "fixtures"
CA_STEP = "{ path=/usr/local/bin/registry-cache-ca ; argv[]=registry-cache-ca }"


class TestRegistryProxy(unittest.TestCase):
    def probe(self, environment, exec_start_pre):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("systemctl", "getent"):
                (Path(tmp) / name).symlink_to(STUBS / f"{name}.sh")
            done = subprocess.run(
                ["bash", str(SCRIPT)],
                env={
                    **os.environ,
                    "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                    "STUB_ENVIRONMENT": environment,
                    "STUB_EXEC_START_PRE": exec_start_pre,
                    "STUB_KNOWN_HOST": "registry-cache",
                },
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_the_registry_cache_is_reported_with_its_first_address(self):
        self.assertEqual(
            self.probe(
                "HTTP_PROXY=http://other:1 HTTPS_PROXY=http://registry-cache:3128/ "
                "NO_PROXY=localhost,10.0.0.0/8",
                CA_STEP,
            ),
            {
                "proxy": "http://registry-cache:3128/",
                "no_proxy": "localhost,10.0.0.0/8",
                "host": "registry-cache",
                "ip": "172.30.0.3",
                "mitm_ca": True,
            },
        )

    def test_a_proxy_that_brings_no_ca_is_not_said_to_replace_certificates(self):
        self.assertIs(
            self.probe("HTTPS_PROXY=http://registry-cache:3128", exec_start_pre="")[
                "mitm_ca"
            ],
            False,
        )

    def test_a_daemon_without_a_proxy_has_nothing_to_pass_on(self):
        self.assertEqual(
            self.probe("", CA_STEP),
            {"proxy": "", "no_proxy": "", "host": "", "ip": "", "mitm_ca": False},
        )


if __name__ == "__main__":
    unittest.main()
