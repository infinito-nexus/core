# covers: tests/integration/ansible/playbooks/_lab.py roles/sys-svc-compose/tasks/utils/kubernetes/addresses.yml roles/sys-svc-compose/tasks/utils/kubernetes/apply.yml group_vars/all/08_networks.yml group_vars/all/18_swarm.yml plugins/filter/kubernetes_servers.py utils/kubernetes/servers.py
"""A deploy that names one server still closes the addresses of all of them."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.integration.ansible.playbooks._lab import HERE, PLAYBOOK
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.kubernetes.policy import role_policy

from . import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles/sys-svc-compose/tasks/utils/kubernetes"
ADDRESSES = {"ansible.builtin.include_tasks": str(TASKS / "addresses.yml")}
GROUP_VARS = PROJECT_ROOT / "group_vars/all"
NETWORKS = GROUP_VARS / "08_networks.yml"
MODES = GROUP_VARS / "18_swarm.yml"
FIXTURES = Path(__file__).with_name("fixtures") / "servers"
RANGES = "NETWORK_KUBERNETES_CLOSED_CIDRS"
AWAY = {
    "ansible_connection": "ssh",
    "ansible_ssh_retries": 0,
    "ansible_host": "127.0.0.1",
    "ansible_port": 1,
}
ADDRESS = "192.0.2.22"
SECOND_CARD = "198.51.100.22/31"
RETURNS = {"ansible.builtin.command": "mv later.json servers.json"}


def _server(name: str, ready: str) -> dict[str, Any]:
    addresses = [
        {"type": "InternalIP", "address": ADDRESS},
        {"type": "InternalIP", "address": "2001:db8::22"},
        {"type": "Hostname", "address": name},
    ]
    return {
        "kind": "Node",
        "metadata": {"name": name},
        "status": {
            "conditions": [{"type": "Ready", "status": ready}],
            "addresses": addresses,
        },
    }


def _rule() -> dict[str, Any]:
    internet = {"ipBlock": {"cidr": "0.0.0.0/0", "except": [SECOND_CARD]}}
    names = {"to": [{"namespaceSelector": {}}], "ports": [{"port": 53}]}
    return role_policy("web-app-a", "internet", {}, egress=[names, {"to": [internet]}])


def _images() -> dict[str, Any]:
    (task,) = [
        task
        for task in load_yaml_any(str(TASKS / "apply.yml"))
        if "kubernetes_image" in task
    ]
    kept = ("when", "loop", "loop_control", "delegate_to")
    return {
        "ansible.builtin.ping": None,
        **{word: task[word] for word in kept if word in task},
    }


def play(
    *steps: dict[str, Any],
    second: dict[str, Any],
    known: tuple[dict[str, Any], ...],
    later: tuple[dict[str, Any], ...] = (),
    silent: bool = False,
) -> subprocess.CompletedProcess[str]:
    """
    Args:
        steps: the tasks for the first of two servers; the second stays out.
        second: how the deploy reaches the second one.
        known: the servers and the network rules as the cluster lists them.
        later: what it lists after the step ``RETURNS``.
        silent: whether the API refuses the first question.
    """
    with tempfile.TemporaryDirectory() as folder:
        inventory, playbook = Path(folder, "hosts.yml"), Path(folder, "play.yml")
        Path(folder, "roles").symlink_to(PROJECT_ROOT / "roles")
        programs = Path(folder, "bin")
        programs.mkdir()
        for name in ("ssh", "kubectl"):
            program = programs / name
            program.write_text(read_text(str(FIXTURES / f"{name}.sh")))
            program.chmod(0o755)
        (programs / "servers.json").write_text(json.dumps({"items": known}))
        (programs / "later.json").write_text(json.dumps({"items": later}))
        if silent:
            (programs / "silent").touch()
        members = {"hosts": {"one": HERE, "two": second}}
        networks = load_yaml_any(str(NETWORKS))
        shared = {
            name: networks[name] for name in ("k3s_deploy_host", "k3s_deploy_port")
        }
        children = {"svc-k3s-member": members}
        dump_yaml(inventory, {"all": {"vars": shared, "children": children}})
        facts = (
            "{{ groups['svc-k3s-member'] | map('extract', hostvars, 'ansible_facts')"
        )
        content = {
            "hosts": "one",
            "any_errors_fatal": True,
            "vars": {
                "STACK_HOST": "one",
                "KUBERNETES_SERVERS": load_yaml_any(str(MODES))["KUBERNETES_SERVERS"],
                "NETWORK_KUBERNETES_POD_CIDR": "10.42.0.0/16",
                "NETWORK_KUBERNETES_SERVICE_CIDR": "10.43.0.0/16",
                "kubernetes_closed_before": networks["kubernetes_closed_before"],
                RANGES: networks[RANGES],
            },
            "tasks": [
                *(
                    {**step, "args": {"chdir": str(programs)}}
                    if step is RETURNS
                    else step
                    for step in steps
                ),
                {"ansible.builtin.debug": {"var": RANGES}},
                {
                    "ansible.builtin.debug": {
                        "msg": f"both read here: {facts} | map(attribute='all_ipv4_addresses')"
                        " | map('sort') | unique | length == 1 }}"
                    }
                },
            ],
        }
        dump_yaml(playbook, [content])
        return subprocess.run(
            [str(PLAYBOOK), "-i", str(inventory), str(playbook)],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "PATH": f"{programs}{os.pathsep}{os.environ['PATH']}",
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_HOME": str(Path(folder, "home")),
                "ANSIBLE_NOCOLOR": "1",
            },
            capture_output=True,
            text=True,
            check=False,
        )


@unittest.skipUnless(PLAYBOOK.is_file(), "ansible-playbook is required")
class TestOneServer(unittest.TestCase):
    def _deploy(
        self, second: dict[str, Any], *known: dict[str, Any], **choice: Any
    ) -> tuple[int, str]:
        steps = choice.pop("steps", (ADDRESSES,))
        done = play(*steps, second=second, known=known, **choice)
        return done.returncode, done.stdout + done.stderr

    def test_the_addresses_of_the_other_server_are_read_first(self) -> None:
        without = play(second=HERE, known=())
        self.assertIn("all_ipv4_addresses", without.stdout + without.stderr)
        code, shown = self._deploy(HERE, _server("two", ready="True"), _rule())
        self.assertEqual(code, 0, shown)
        self.assertIn("10.42.0.0/16", shown)
        self.assertNotIn("has no attribute", shown)
        self.assertIn("both read here: True", shown)
        self.assertNotIn(SECOND_CARD, shown)

    def test_a_lost_server_keeps_every_address_closed_that_was_closed(self) -> None:
        code, shown = self._deploy(AWAY, _server("two", ready="Unknown"), _rule())
        self.assertEqual(code, 0, shown)
        self.assertIn(ADDRESS, shown)
        self.assertIn("2001:db8::22", shown)
        self.assertIn(SECOND_CARD, shown)

    def test_a_cluster_that_elects_a_leader_is_asked_again(self) -> None:
        code, shown = self._deploy(HERE, _server("two", ready="True"), silent=True)
        self.assertEqual(code, 0, shown)
        self.assertIn("both read here: True", shown)

    def test_a_server_that_left_the_cluster_stops_no_deploy(self) -> None:
        code, shown = self._deploy(AWAY, _server("three", ready="True"), _rule())
        self.assertEqual(code, 0, shown)
        self.assertNotIn(ADDRESS, shown)
        self.assertIn(SECOND_CARD, shown)

    def test_a_server_the_cluster_does_not_hear_is_read_while_it_answers(self) -> None:
        with socket.create_server(("127.0.0.1", 0)) as listening:
            port = listening.getsockname()[1]
            reached = {**HERE, "ansible_host": "127.0.0.1", "ansible_port": port}
            for known in ((_server("two", ready="Unknown"),), ()):
                with self.subTest(known=len(known)):
                    code, shown = self._deploy(reached, *known, _rule())
                    self.assertEqual(code, 0, shown)
                    self.assertIn("both read here: True", shown)
                    self.assertNotIn(SECOND_CARD, shown)

    def test_a_server_that_comes_back_is_read_again(self) -> None:
        code, shown = self._deploy(
            {**HERE, "ansible_host": "127.0.0.1", "ansible_port": 1},
            _server("two", ready="Unknown"),
            _rule(),
            later=(_server("two", ready="True"), _rule()),
            steps=(ADDRESSES, RETURNS, ADDRESSES),
        )
        self.assertEqual(code, 0, shown)
        self.assertIn("both read here: True", shown)
        self.assertNotIn(SECOND_CARD, shown)

    def test_a_lost_server_gets_no_images(self) -> None:
        code, shown = self._deploy(
            AWAY, _server("two", ready="Unknown"), steps=(ADDRESSES, _images())
        )
        self.assertEqual(code, 0, shown)
        self.assertIn("(item=one)", shown)

    def test_a_server_the_cluster_still_uses_stops_the_deploy(self) -> None:
        code, shown = self._deploy(AWAY, _server("two", ready="True"))
        self.assertNotEqual(code, 0, shown)
        self.assertIn("No route to host", shown)


if __name__ == "__main__":
    unittest.main()
