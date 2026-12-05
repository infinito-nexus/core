from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from utils.networks.reachability import TOR, network

if TYPE_CHECKING:
    from collections.abc import Mapping

FIXTURES = Path(__file__).parent / "fixtures"
ONION_PORTS = FIXTURES / "probe" / "onion_ports.sh"


def run_probe(
    script: str,
    vhosts: tuple[str, ...],
    curl: Path,
    retries: int,
    curl_env: Mapping[str, str],
) -> subprocess.CompletedProcess[str]:
    """Args:
        script: the text of test.sh to run.
        vhosts: the vhost names the scratch servers dir holds under http/.
        curl: the curl stub fixture; it finds its own directory in "$0".
        retries: RETRIES of the run.
        curl_env: extra environment variables the curl stub reads.

    Returns:
        The finished probe of public Tor, run from a scratch directory whose
        onion_ports.py stub passes, so the domain probes alone decide it.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "http").mkdir()
        for vhost in vhosts:
            (root / "http" / f"{vhost}.conf").write_text("", encoding="utf-8")
        (root / "test.sh").write_text(script, encoding="utf-8")
        (root / "onion_ports.py").symlink_to(ONION_PORTS)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (bin_dir / "curl").symlink_to(curl)
        return subprocess.run(
            ["bash", str(root / "test.sh")],
            env={
                **curl_env,
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "TOR_SOCKS": "tor:9050",
                "ONION_SUFFIX": network(TOR).suffix,
                "NGINX_SERVERS_DIR": str(root),
                "RETRIES": str(retries),
                "SLEEP_SECONDS": "0",
                "TOR_DNSMASQ_CONF": str(root / "tor-onion.conf"),
                "TOR_CONTAINER": "tor",
                "TOR_FLAVOR": "public",
            },
            capture_output=True,
            text=True,
            check=False,
        )
