from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.networks.reachability import TOR, network

from . import PROJECT_ROOT

TEST_SH = PROJECT_ROOT / "roles" / "svc-net-tor" / "files" / "test" / "test.sh"
ONION = f"mirror.node{network(TOR).suffix}"
TOR_CURL = """\
import os
import sys
from pathlib import Path

args = sys.argv[1:]
proxies = [args[i + 1] for i, arg in enumerate(args[:-1]) if arg in ("--proxy", "--socks5-hostname")]
if not proxies:
    print(200, end="")
    sys.exit(0)
authority = proxies[-1].split("://", 1)[-1]
isolation = authority.rpartition("@")[0]
dead = Path(os.environ["DEAD_CIRCUITS"])
known = dead.read_text(encoding="utf-8").splitlines() if dead.exists() else []
if os.environ["TOR_ANSWERS"] == "never" or isolation in known:
    print("000", end="")
    sys.exit(28)
if not known:
    dead.write_text(isolation + "\\n", encoding="utf-8")
    print("000", end="")
    sys.exit(28)
print(200, end="")
"""


def _run(tor_answers: str) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        shutil.copy(TEST_SH, root / "test.sh")
        (root / "onion_ports.py").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (root / "onion_ports.py").chmod(0o755)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (bin_dir / "curl").write_text(
            f"#!{sys.executable}\n{TOR_CURL}", encoding="utf-8"
        )
        (bin_dir / "curl").chmod(0o755)
        return subprocess.run(
            ["bash", str(root / "test.sh"), ONION],
            env={
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "DEAD_CIRCUITS": str(root / "dead-circuits"),
                "TOR_ANSWERS": tor_answers,
                "TOR_SOCKS": "127.0.0.1:9050",
                "ONION_SUFFIX": network(TOR).suffix,
                "NGINX_SERVERS_DIR": str(root),
                "RETRIES": "2",
                "SLEEP_SECONDS": "0",
                "TOR_DNSMASQ_CONF": str(root / "tor-onion.conf"),
                "TOR_CONTAINER": "tor",
                "TOR_FLAVOR": "public",
            },
            capture_output=True,
            text=True,
            check=False,
        )


class TestOnionProbeIsolation(unittest.TestCase):
    def test_a_retry_does_not_wait_on_the_circuit_that_failed_before(self) -> None:
        result = _run("after_first_circuit")
        self.assertIn(f"[OK]   {ONION}", result.stdout, result.stdout + result.stderr)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_an_onion_no_circuit_reaches_still_fails(self) -> None:
        result = _run("never")
        self.assertIn(f"[FAIL] {ONION}", result.stdout, result.stdout + result.stderr)
        self.assertEqual(result.returncode, 1)


if __name__ == "__main__":
    unittest.main()
