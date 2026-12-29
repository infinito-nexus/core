# covers: utils/roles/applications/wazuh/agents.py
from __future__ import annotations

import json
import unittest
from typing import ClassVar

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.networks.mesh import peer_address
from utils.roles.applications.wazuh.agents import (
    agent_port,
    agent_sources,
    alternative_names,
    endpoint_host,
    enrolment_reason,
    mesh_addresses,
    served_hosts,
    watched_hosts,
)
from utils.roles.mapping import ROLE_FILE_META_SERVICES

WANTED = {"manager": "node-1:8600", "authority": "ab12", "revision": 1}
HELD = "007 node-2"
LISTED = [{"id": "007", "status": "active"}]


class TestTheAgentPortKnowsItsHosts(unittest.TestCase):
    def test_every_address_of_a_host_is_a_source_once(self) -> None:
        self.assertEqual(
            {
                "ipv4": ["10.0.0.9", "10.0.0.10", "127.0.0.1"],
                "ipv6": ["::1", "2001:db8::7"],
            },
            agent_sources(
                [
                    "10.0.0.10 STREAM node-1\n10.0.0.10 DGRAM\n",
                    "10.0.0.9 STREAM node-2\n2001:db8::7 STREAM\n",
                ]
            ),
        )

    def test_a_host_without_an_address_opens_nothing(self) -> None:
        self.assertEqual(
            {"ipv4": ["127.0.0.1"], "ipv6": ["::1"]},
            agent_sources(["", "127.0.1.1 STREAM node-1\n", "fe80::1%eth0 STREAM\n"]),
        )


class TestAHostIsKnownOnEveryMesh(unittest.TestCase):
    applications: ClassVar[dict] = {
        "svc-net-wireguard": {
            "networks": {
                "interfaces": [
                    {
                        "name": "home",
                        "host": "node-1",
                        "primary": True,
                        "address": "10.1.0.1",
                        "peers": [{"host": "node-2", "address": "10.1.0.2"}],
                    },
                    {
                        "name": "office",
                        "host": "node-1",
                        "address": "10.2.0.1",
                        "peers": [{"host": "node-3", "address": "10.2.0.3"}],
                    },
                    {"name": "office", "host": "node-3", "address": "10.2.0.3"},
                ]
            }
        }
    }

    def test_a_host_has_its_address_on_every_mesh(self) -> None:
        self.assertEqual(
            ["10.1.0.1", "10.2.0.1"], mesh_addresses(self.applications, "node-1")
        )

    def test_the_address_a_host_dials_is_one_of_them(self) -> None:
        listed_by_node_3 = {
            "svc-net-wireguard": {
                "networks": {
                    "interfaces": [
                        {
                            "name": "office",
                            "host": "node-3",
                            "primary": True,
                            "address": "10.2.0.3",
                            "peers": [{"host": "node-1", "address": "10.2.0.1"}],
                        }
                    ]
                }
            }
        }
        self.assertIn(
            peer_address(listed_by_node_3, "node-3", "node-1"),
            mesh_addresses(self.applications, "node-1"),
        )

    def test_a_host_off_the_mesh_has_none(self) -> None:
        self.assertEqual([], mesh_addresses(None, "node-1"))
        self.assertEqual([], mesh_addresses(self.applications, "node-9"))


class TestAManagerHasToHearItsHosts(unittest.TestCase):
    def _host(self, family: str, *groups: str, **more) -> dict:
        facts = {"distribution": family, "os_family": family}
        return {"group_names": [*groups], "ansible_facts": facts, **more}

    def _served(self, manager: str, swarm: bool) -> list[str]:
        hosts, managers = ["node-1", "node-2", "node-3"], ["node-1", "node-2"]
        return served_hosts(hosts, managers, manager, swarm)

    def test_a_host_belongs_to_its_own_manager_or_to_the_first(self) -> None:
        self.assertEqual(["node-1", "node-3"], self._served("node-1", swarm=False))
        self.assertEqual(["node-2"], self._served("node-2", swarm=False))

    def test_one_manager_serves_a_whole_swarm(self) -> None:
        self.assertEqual(
            ["node-1", "node-2", "node-3"], self._served("node-1", swarm=True)
        )

    def test_the_hosts_without_an_agent_are_left_out(self) -> None:
        off = {
            "sys-svc-wazuh-agent": {
                "services": {"svc-wazuh-agent": {"state": "absent"}}
            }
        }
        left_out = {
            "arch": self._host("Archlinux", "web-app-matomo"),
            "desk": self._host("Debian", "dsk-code"),
            "mesh-desk": self._host("Debian", "dsk-code", "svc-net-wireguard"),
            "off": self._host("Debian", "web-app-matomo", applications=off),
        }
        kept = {
            "app": self._host("RedHat", "web-app-matomo"),
            "served-desk": self._host("Debian", "dsk-code", "web-app-matomo"),
            "worker": self._host("Debian", "svc-swarm-node", applications={}),
        }
        hostvars = {**left_out, **kept}
        self.assertEqual([*kept], watched_hosts(hostvars, hostvars, PROJECT_ROOT))

    def test_its_port_is_the_one_its_host_sets_or_the_role_declares(self) -> None:
        services = PROJECT_ROOT / "roles/web-app-wazuh" / ROLE_FILE_META_SERVICES
        declared = load_yaml_any(str(services))["wazuh"]["ports"]["public"]["api"]
        wanted = {
            "set": ({"ports": {"public": {"api": 8699}}}, 8699),
            "another port set": ({"ports": {"internal": {"api": 1}}}, declared),
            "nothing set": ({}, declared),
        }
        for case, (wazuh, port) in wanted.items():
            with self.subTest(case=case):
                given = {"web-app-wazuh": {"services": {"wazuh": wazuh}}}
                self.assertEqual(port, agent_port(given, PROJECT_ROOT))
        self.assertEqual(declared, agent_port(None, PROJECT_ROOT))


class TestTheListenerIsNamedAsItIsDialled(unittest.TestCase):
    def test_names_and_addresses_are_told_apart(self) -> None:
        self.assertEqual(
            "DNS:wazuh.manager,DNS:node-1,IP:10.0.0.9,IP:2001:db8::7",
            alternative_names(
                ["wazuh.manager", "node-1", "", "10.0.0.9", "node-1", "2001:db8::7"]
            ),
        )

    def test_an_ipv6_address_stands_in_brackets_before_a_port(self) -> None:
        self.assertEqual("[2001:db8::7]", endpoint_host("2001:db8::7"))
        self.assertEqual("node-1", endpoint_host("node-1"))


class TestAHostIsEnrolledOnlyWhenItHasTo(unittest.TestCase):
    def _reason(self, **given) -> str:
        good = {
            "held": HELD,
            "stamp": json.dumps(WANTED),
            "wanted": WANTED,
            "listed": LISTED,
        }
        return enrolment_reason(**good | given)

    def test_a_good_key_stays(self) -> None:
        self.assertEqual("", self._reason())
        self.assertEqual("", self._reason(wanted=WANTED | {"revision": "1"}))

    def test_every_fault_enrols_the_host_again(self) -> None:
        faults = {
            "no key": {"held": ""},
            "removed on the manager": {"listed": []},
            "another agent took the name": {"listed": [{"id": "008"}]},
            "a second agent has the name": {"listed": [*LISTED, {"id": "008"}]},
            "enrolled by hand": {"stamp": ""},
            "rotated": {"wanted": WANTED | {"revision": 2}},
            "new authority": {"wanted": WANTED | {"authority": "cd34"}},
            "manager moved": {"wanted": WANTED | {"manager": "node-3:8600"}},
        }
        for fault, given in faults.items():
            with self.subTest(fault=fault):
                self.assertTrue(self._reason(**given))


if __name__ == "__main__":
    unittest.main()
