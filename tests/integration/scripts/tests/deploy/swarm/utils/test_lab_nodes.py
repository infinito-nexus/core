"""The routines that visit every lab node follow the topology of the row."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SWARM = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "swarm"
EXPORT = SWARM / "utils" / "topology" / "export.sh"
NODE_SRC = SWARM / "utils" / "node_src.sh"
NODES_NET_GONE = SWARM / "routine" / "backup" / "04_stack" / "nodes_net_gone.sh"
DOCKER_STUB = Path(__file__).parent / "fixtures" / "call_logging_docker_stub.sh"
SWARM_NODES = {
    "standalone": {"mgr-01", "wrk-01", "wrk-02"},
    "ha": {"mgr-01", "mgr-02", "mgr-03", "wrk-01"},
}
SIDE_NODES = {"nfs-server", "bkp-01"}


def _visited(topology: str, command: list[str], root: Path) -> set[str]:
    """Run one routine against a docker that only records its calls.

    Args:
        topology: ``standalone`` or ``ha``.
        command: the script and its arguments.
        root: an empty directory for the stand-in and its record.

    Returns:
        The lab nodes the routine called, without the cluster prefix.
    """
    (root / "docker").symlink_to(DOCKER_STUB)
    github_env = root / "github.env"
    env = {
        **os.environ,
        "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
        "STUB_CALLS": str(root / "calls"),
        "GITHUB_ENV": str(github_env),
        "SWARM_NAME": "demo",
        "INFINITO_SWARM_DB_TOPOLOGY": topology,
        "INFINITO_NODE_SRC_DIR": "/opt/src/infinito",
    }
    subprocess.run(["bash", str(EXPORT)], env=env, check=True)
    env.update(
        line.split("=", 1) for line in read_text(str(github_env)).splitlines() if line
    )
    subprocess.run(["bash", *command], env=env, check=True, capture_output=True)
    calls = [line.split("\x1f") for line in read_text(str(root / "calls")).splitlines()]
    return {
        word.removeprefix("demo-swarm-").removeprefix("demo-")
        for call in calls
        for word in call
        if word.startswith("demo-")
    }


class TestLabNodes(unittest.TestCase):
    def test_every_node_gets_the_source_tree(self) -> None:
        for topology, nodes in SWARM_NODES.items():
            with self.subTest(topology), tempfile.TemporaryDirectory() as tmp:
                tree = Path(tmp) / "tree"
                tree.mkdir()
                (tree / "file").touch()
                root = Path(tmp) / "run"
                root.mkdir()
                self.assertEqual(
                    nodes | SIDE_NODES,
                    _visited(topology, [str(NODE_SRC), str(tree)], root),
                )

    def test_the_network_check_visits_the_swarm_nodes_of_the_row(self) -> None:
        for topology, nodes in SWARM_NODES.items():
            with self.subTest(topology), tempfile.TemporaryDirectory() as tmp:
                self.assertEqual(
                    nodes,
                    _visited(
                        topology,
                        [str(NODES_NET_GONE), "postgres", "/opt/src/infinito"],
                        Path(tmp),
                    ),
                )


if __name__ == "__main__":
    unittest.main()
