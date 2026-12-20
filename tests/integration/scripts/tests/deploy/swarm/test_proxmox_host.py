from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

PROVISION = (
    PROJECT_ROOT / "scripts/tests/deploy/swarm/routine/02_provision_inventory.sh"
)
FIXTURES = Path(__file__).parent / "fixtures"
TOPOLOGY = FIXTURES / "proxmox" / "topology.sh"
MANAGER_VARS = "manager: true\n"
PROVISION_STUB = FIXTURES / "proxmox" / "python3.sh"


class TestProxmoxLab(unittest.TestCase):
    def test_the_host_gets_the_host_vars_of_the_manager(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ("routine", "utils", "bin"):
                (root / folder).mkdir()
            script = root / "routine" / PROVISION.name
            script.symlink_to(PROVISION)
            (root / "utils" / "_context.sh").symlink_to(TOPOLOGY)
            (root / "bin" / "python3").symlink_to(PROVISION_STUB)
            inventory = root / "inv"
            done = subprocess.run(
                ["bash", str(script)],
                env={
                    "PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                    "INFINITO_INVENTORY_DIR": str(inventory),
                    "INFINITO_INVENTORY_VARS_FILE": "vars.yml",
                    "INFINITO_GHCR_MIRROR": "false",
                    "STUB_MANAGER_VARS": MANAGER_VARS,
                    "REAL_PYTHON": sys.executable,
                    "PYTHONPATH": str(PROJECT_ROOT),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(
                read_text(str(inventory / "host_vars" / "pve.yml")), MANAGER_VARS
            )


if __name__ == "__main__":
    unittest.main()
