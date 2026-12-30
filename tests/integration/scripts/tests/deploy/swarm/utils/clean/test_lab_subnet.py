from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

UTILS = Path("scripts") / "tests" / "deploy" / "swarm" / "utils"
LAB_SUBNET = UTILS / "clean" / "lab_subnet.sh"
PATHS = Path("group_vars") / "all" / "05_paths.yml"
FIXTURES = Path(__file__).parent / "fixtures"
NETWORK = "other-swarm-lab"


def reclaim(*containers: str) -> list[str]:
    """Run lab_subnet.sh on a subnet that a network of another cluster holds.

    Args:
        containers: the containers on that network; only ``lab-node`` carries
            the label of the lab.

    Returns:
        Every call of docker and of the two unmount scripts, in order.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        log = Path(tmp) / "calls.log"
        links = {
            root / LAB_SUBNET: PROJECT_ROOT / LAB_SUBNET,
            root / PATHS: PROJECT_ROOT / PATHS,
            root / UTILS / "unmount" / "nfs_mounts.sh": FIXTURES / "log_call.sh",
            root / UTILS / "unmount" / "host_state.sh": FIXTURES / "log_call.sh",
            root / "scripts" / "meta" / "env" / "load.sh": Path(os.devnull),
            root / "bin" / "docker": FIXTURES / "docker.sh",
        }
        for link, target in links.items():
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)
        env = {k: v for k, v in os.environ.items() if k != "BASH_ENV"}
        env.update(
            PATH=os.pathsep.join(
                (
                    str(root / "bin"),
                    str(Path(sys.executable).parent),
                    os.environ["PATH"],
                )
            ),
            STUB_LOG=str(log),
            STUB_CONTAINERS=" ".join(containers),
            INFINITO_SWARM_LAB_SUBNET="198.51.100.0/24",
            INFINITO_SWARM_LAB_NET_NAME="swarm-lab",
            INFINITO_SWARM_TEST_LABEL="infinito.swarm-test",
        )
        subprocess.run(
            ["bash", str(root / LAB_SUBNET)],
            env=env,
            capture_output=True,
            check=True,
        )
        return log.read_text().splitlines()  # nocheck: cache-read  stub call log


def detached(calls: list[str]) -> list[str]:
    return [call for call in calls if call.startswith("nfs_mounts.sh")]


class TestLabSubnet(unittest.TestCase):
    def test_only_the_lab_node_loses_its_nfs_shares(self) -> None:
        calls = reclaim("lab-node", "stack-target")
        self.assertEqual(detached(calls), ["nfs_mounts.sh lab-node"])
        self.assertIn("docker rm -f lab-node", calls)

    def test_a_container_outside_the_lab_only_leaves_the_network(self) -> None:
        calls = reclaim("stack-target")
        self.assertEqual(detached(calls), [])
        self.assertEqual(
            [call for call in calls if call.endswith("stack-target")],
            [f"docker network disconnect -f {NETWORK} stack-target"],
        )


if __name__ == "__main__":
    unittest.main()
