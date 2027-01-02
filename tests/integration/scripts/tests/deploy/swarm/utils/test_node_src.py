# covers: scripts/tests/deploy/swarm/utils/node_src.sh
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "scripts/tests/deploy/swarm/utils/node_src.sh"
NODES = {
    "MGR": "mgr-01",
    "WRK1": "wrk-01",
    "WRK2": "wrk-02",
    "NFS_SERVER": "nfs",
    "BACKUP_NODE": "bkp-01",
}
DOCKER = Path(__file__).parent / "fixtures/docker.sh"


class TestNodeSrc(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        base = Path(scratch.name)
        self.nodes = base / "nodes"
        tree = base / "tree"
        for name in ("locale/de/core.po", "roles/x/locale/x.yml", "Makefile"):
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).touch()
        for node in NODES.values():
            (self.nodes / node / "src").mkdir(parents=True)
            (self.nodes / node / "src/stale").touch()
        stub = base / "bin/docker"
        stub.parent.mkdir()
        stub.symlink_to(DOCKER)
        self.done = subprocess.run(
            ["bash", str(SCRIPT), str(tree)],
            env={
                "PATH": f"{stub.parent}:/usr/bin:/bin",
                "STUB_NODES": str(self.nodes),
                "INFINITO_NODE_SRC_DIR": "src",
                **NODES,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def files(self, node: str) -> set[str]:
        src = self.nodes / node / "src"
        found = src.rglob("*")  # nocheck: project-walk  tempdir node
        return {str(f.relative_to(src)) for f in found if f.is_file()}

    def test_every_node_gets_the_tree_and_only_service_nodes_the_catalogs(self):
        self.assertEqual(0, self.done.returncode, self.done.stderr)
        bare = {"Makefile", "roles/x/locale/x.yml"}
        for key, node in NODES.items():
            with self.subTest(node=key):
                catalogs = (
                    set()
                    if key in {"NFS_SERVER", "BACKUP_NODE"}
                    else {"locale/de/core.po"}
                )
                self.assertEqual(bare | catalogs, self.files(node))


if __name__ == "__main__":
    unittest.main()
