# covers: roles/web-app-wazuh/** roles/sys-svc-wazuh-agent/meta/** group_vars/** plugins/** utils/**
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.utils.local_play import by_group, run_plays, write_inventory
from utils import PROJECT_ROOT

ROLE = "web-app-wazuh"
FIXTURES = Path(__file__).parent / "fixtures"
ASSETS = PROJECT_ROOT / "roles" / ROLE / "tests/e2e/cli"
TEMPLATE = PROJECT_ROOT / "roles" / ROLE / "templates/test.env.j2"
CONTAINER, PORT = "manager-of-the-test", 4321
HOSTS = {
    "manager": ([ROLE], "Debian"),
    "peer": ([ROLE, "web-app-matomo"], "Debian"),
    "app": (["web-app-matomo"], "RedHat"),
    "arch": (["web-app-matomo"], "Archlinux"),
    "desk": (["dsk-code"], "Debian"),
}
FACTS = {
    "os_family": "{{ family }}",
    "distribution": "{{ family }}",
    "cacheable": True,
}
PAUSED = {"name": ROLE, "tasks_from": "agents/paused.yml", "public": True}


class TestTheDeployTestCountsTheAgents(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        for name in ("group_vars", "roles", "tasks"):
            (self.work / name).symlink_to(PROJECT_ROOT / name)
        (self.work / "bin").mkdir()
        container = self.work / "bin/container"
        shutil.copy(FIXTURES / "_container.py", container)
        container.chmod(0o755)

    def _render(self, hosts: dict[str, tuple[list[str], str]]) -> None:
        """
        Args:
            hosts: the groups and the family of every host that is deployed.
        """
        write_inventory(
            self.work,
            by_group({host: groups for host, (groups, _family) in hosts.items()}),
            {host: {"family": family} for host, (_groups, family) in hosts.items()},
        )
        environment = {
            "src": str(TEMPLATE),
            "dest": f"{self.work}/{{{{ inventory_hostname }}}}.env",
        }
        assets = {"src": f"{ASSETS}/", "dest": f"{self.work}/stage/", "mode": "0755"}
        render = {
            "when": f"'{ROLE}' in group_names",
            "block": [
                {"applications_carrier": {}},
                {"ansible.builtin.include_role": PAUSED},
                {
                    "ansible.builtin.template": environment,
                    "vars": {"CLI_LOCAL_CID": CONTAINER},
                },
                {"ansible.builtin.copy": assets, "throttle": 1},
            ],
        }
        steps = ({"ansible.builtin.set_fact": FACTS}, render)
        services = {"manager": {"ports": {"internal": {"api": PORT}}}}
        green, output = run_plays(
            self.work,
            [
                {"hosts": "all", "gather_facts": False, "tasks": [step]}
                for step in steps
            ],
            {"applications": {ROLE: {"services": services}}},
        )
        self.assertTrue(green, output)

    def _verdict(self, host: str, agents: list[tuple[str, str]]) -> tuple[bool, str]:
        """
        Args:
            host: the host whose manager is asked.
            agents: name and status of every agent it lists.

        Returns:
            Whether the test is green, and what it printed.
        """
        listed = [
            {"id": f"{number:03}", "name": name, "status": status}
            for number, (name, status) in enumerate(agents, 1)
        ]
        manager = self.work / "manager.json"
        manager.write_text(
            json.dumps({"container": CONTAINER, "port": PORT, "agents": listed})
        )
        done = subprocess.run(
            ["bash", "-a", "stage/test.sh"],
            cwd=self.work,
            env={
                "BASH_ENV": str(self.work / f"{host}.env"),
                "PATH": f"{self.work / 'bin'}:{os.environ['PATH']}",
                "PYTHONPATH": str(PROJECT_ROOT),
                "FAKE_MANAGER": str(manager),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode == 0, done.stdout + done.stderr

    def _assert_counts(self, host: str, watched: list[str]) -> None:
        """
        Args:
            host: the host whose manager is asked.
            watched: the hosts that have to have an agent there.
        """
        active = [(name, "active") for name in watched]
        other = [("wazuh.manager", "active"), ("arch", "disconnected")]
        green, output = self._verdict(host, active + other)
        self.assertTrue(green, output)
        for name in watched:
            rest = [agent for agent in active if agent[0] != name]
            faults = {
                "none": rest,
                "silent": [*rest, (name, "disconnected")],
                "two": [*rest, (name, "active"), (name, "active")],
                "an old one": [*rest, (name, "active"), (name, "never_connected")],
            }
            for fault, agents in faults.items():
                with self.subTest(host=name, fault=fault):
                    green, output = self._verdict(host, agents)
                    self.assertFalse(green, output)
                    self.assertIn(f"FAIL: {name} ", output)
                    self.assertIn(f"1 of {len(watched)} hosts", output)

    def test_every_compose_manager_counts_its_own_hosts(self) -> None:
        self._render(HOSTS)
        self._assert_counts("manager", ["app", "manager"])
        self._assert_counts("peer", ["peer"])

    def test_one_manager_counts_the_whole_swarm(self) -> None:
        node = "svc-swarm-node"
        self._render(
            {
                "manager": ([ROLE, node, "svc-swarm-manager"], "Debian"),
                "worker-1": ([ROLE, node, "svc-swarm-worker"], "Debian"),
                "worker-2": ([node, "svc-swarm-worker"], "Debian"),
                "arch": ([node, "svc-swarm-worker"], "Archlinux"),
            }
        )
        self._assert_counts("manager", ["manager", "worker-1", "worker-2"])

    def test_a_deploy_without_a_host_to_watch_says_so(self) -> None:
        self._render({"manager": ([ROLE], "Archlinux")})
        green, output = self._verdict("manager", [])
        self.assertTrue(green, output)
        self.assertEqual(["SKIP"], [line.split(":")[0] for line in output.splitlines()])


if __name__ == "__main__":
    unittest.main()
