from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.networks.reachability import TOR, network

from . import PROJECT_ROOT

TEST_SH = PROJECT_ROOT / "roles" / "svc-net-tor" / "files" / "test" / "test.sh"
ONION = f"mirror.node{network(TOR).suffix}"
TOR_CURL = """\
proxy=""
while [[ "$#" -gt 0 ]]; do
	case "$1" in
	--proxy | --socks5-hostname)
		proxy="$2"
		shift 2
		;;
	*) shift ;;
	esac
done
if [[ -z "${proxy}" ]]; then
	printf 200
	exit 0
fi
authority="${proxy#*://}"
isolation=""
[[ "${authority}" == *@* ]] && isolation="${authority%@*}"
if [[ "${TOR_ANSWERS}" == never ]] || grep -qxF -- "${isolation}" "${DEAD_CIRCUITS}" 2>/dev/null; then
	printf 000
	exit 28
fi
if [[ ! -s "${DEAD_CIRCUITS}" ]]; then
	printf '%s\\n' "${isolation}" >"${DEAD_CIRCUITS}"
	printf 000
	exit 28
fi
printf 200
"""


def _stub(path: Path, body: str) -> None:
    path.write_text(f"#!/usr/bin/env bash\n{body}\n", encoding="utf-8")
    path.chmod(0o755)


def _run(tor_answers: str) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        shutil.copy(TEST_SH, root / "test.sh")
        _stub(root / "onion_ports.py", "exit 0")
        bin_dir = root / "bin"
        bin_dir.mkdir()
        _stub(bin_dir / "curl", TOR_CURL)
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
