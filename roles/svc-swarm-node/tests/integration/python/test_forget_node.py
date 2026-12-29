"""Forget a lost Swarm node that ran Redis and check in which order things change."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.yaml import dump_yaml

STAND_IN = Path(__file__).with_name("fixtures") / "redis_swarm.sh"
HOSTS = ("wrk-01", "wrk-02", "new-01")
LOST = "wrk-03"


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class TestForgetNode(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        (self.work / "roles").symlink_to(PROJECT_ROOT / "roles")
        self.bin = self.work / "bin"
        self.bin.mkdir()
        for name in ("docker", "container", "resolve-container-id"):
            shutil.copy(STAND_IN, self.bin / name)
        self.calls = self.work / "calls"
        self.calls.touch()

    def _forget(self, waiting):
        """Returns: the exit code of the step and the calls that changed something."""
        hosts = {host: {"ansible_connection": "local"} for host in HOSTS}
        dump_yaml(
            self.work / "inventory.yml",
            {
                "all": {
                    "children": {
                        "svc-db-redis": {"hosts": hosts},
                        "svc-swarm-manager": {"hosts": {HOSTS[0]: {}}},
                        "svc-swarm-node": {"hosts": {host: {} for host in HOSTS}},
                    }
                }
            },
        )
        dump_yaml(
            self.work / "play.yml",
            [
                {
                    "name": "Forget a lost node",
                    "hosts": HOSTS[0],
                    "gather_facts": False,
                    "vars": {
                        "ansible_python_interpreter": sys.executable,
                        "applications": {
                            "svc-db-redis": {"services": {"redis": {}, "sentinel": {}}}
                        },
                        "BIN_RESOLVE_CONTAINER_ID": str(
                            self.bin / "resolve-container-id"
                        ),
                        "DEPLOYMENT_MODE": "swarm",
                        "STACK_HOST": HOSTS[0],
                        "SWARM_FORGET_NODE": LOST,
                    },
                    "tasks": [
                        {
                            "name": "Forget it",
                            "ansible.builtin.include_role": {
                                "name": "svc-swarm-node",
                                "tasks_from": "forget_node.yml",
                            },
                        }
                    ],
                }
            ],
        )
        run = subprocess.run(
            [
                "ansible-playbook",
                "-i",
                str(self.work / "inventory.yml"),
                str(self.work / "play.yml"),
            ],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_LOCAL_TEMP": str(self.work / "ansible-local"),
                "CALLS": str(self.calls),
                "PATH": f"{self.bin}:{os.environ['PATH']}",
                "PYTHONPATH": str(PROJECT_ROOT),
                "WAITING": waiting,
            },
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
        self.output = run.stdout + run.stderr
        calls = self.calls.read_text(encoding="utf-8")  # nocheck: cache-read  own log
        return run.returncode, calls.splitlines()

    def test_a_waiting_redis_master_stops_the_step_before_anything_changes(self):
        code, calls = self._forget(waiting="1")
        self.assertNotEqual(code, 0, self.output)
        self.assertIn("The Sentinels name redis-wrk-01 as", self.output)
        self.assertEqual(calls, [])

    def test_a_healthy_cluster_loses_the_node_and_then_its_memory_of_it(self):
        code, calls = self._forget(waiting="")
        self.assertEqual(code, 0, self.output)
        self.assertEqual(
            calls,
            [
                "docker node rm",
                "reset redis-sentinel-wrk-01",
                "reset redis-sentinel-wrk-02",
            ],
        )


if __name__ == "__main__":
    unittest.main()
