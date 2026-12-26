# covers: roles/sys-svc-compose/tasks/utils/kubernetes/apply.yml group_vars/all/08_networks.yml
"""A deploy that names one server still closes the addresses of all of them."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import dump_yaml, load_yaml_any

from . import PROJECT_ROOT

APPLY = PROJECT_ROOT / "roles/sys-svc-compose/tasks/utils/kubernetes/apply.yml"
NETWORKS = PROJECT_ROOT / "group_vars/all/08_networks.yml"
RANGES = "NETWORK_KUBERNETES_CLOSED_CIDRS"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")


def play(*steps: dict) -> subprocess.CompletedProcess[str]:
    """
    Args:
        steps: the tasks for the first of two servers; the second stays out.
    """
    host = {
        "ansible_connection": "local",
        "ansible_python_interpreter": sys.executable,
    }
    with tempfile.TemporaryDirectory() as folder:
        inventory, playbook = Path(folder, "hosts.yml"), Path(folder, "play.yml")
        members = {"hosts": {"one": host, "two": host}}
        dump_yaml(inventory, {"all": {"children": {"svc-k3s-member": members}}})
        content = {
            "hosts": "one",
            "vars": {
                "NETWORK_KUBERNETES_POD_CIDR": "10.42.0.0/16",
                "NETWORK_KUBERNETES_SERVICE_CIDR": "10.43.0.0/16",
                RANGES: load_yaml_any(str(NETWORKS))[RANGES],
            },
            "tasks": [*steps, {"ansible.builtin.debug": {"var": RANGES}}],
        }
        dump_yaml(playbook, [content])
        return subprocess.run(
            [str(PLAYBOOK), "-i", str(inventory), str(playbook)],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_HOME": str(Path(folder, "home")),
                "ANSIBLE_NOCOLOR": "1",
            },
            capture_output=True,
            text=True,
            check=False,
        )


class TestOneServer(unittest.TestCase):
    def test_the_addresses_of_the_other_server_are_read_first(self) -> None:
        reads = [
            task
            for task in load_yaml_any(str(APPLY))
            if "ansible.builtin.setup" in task
        ]
        without, with_them = play(), play(*reads)
        self.assertIn("all_ipv4_addresses", without.stdout + without.stderr)
        self.assertEqual(with_them.returncode, 0, with_them.stdout + with_them.stderr)
        self.assertIn("10.42.0.0/16", with_them.stdout)
        self.assertNotIn("has no attribute", with_them.stdout)


if __name__ == "__main__":
    unittest.main()
