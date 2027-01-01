# covers: roles/web-app-nod/vars/main.yml roles/web-app-nod/tasks/utils/stack/guard.yml roles/web-app-nod/tests/unit/*/** utils/**
"""Which addresses of the host the firewall closes, and when the deploy stops.

Everything renders with Ansible's own engine, because it reads a backslash in a
template differently from plain Jinja.
"""

from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.templating.ansible import _trust_as_template

ROLE = PROJECT_ROOT / "roles/web-app-nod"
LOOPBACK = "127.0.0.1"
PUBLIC = "203.0.113.7"
SECOND = "198.51.100.9"


def load(path: str):
    return DataLoader().load_from_file(str(ROLE / path), trusted_as_template=True)


VARS = load(ROLE_FILE_VARS_MAIN)
GUARD = load("tasks/utils/stack/guard.yml")


def addresses(configured: str, *held: str) -> list[str]:
    """The addresses the firewall closes.

    Args:
        configured: ``networks.internet.ip4`` of the operator.
        held: what the host reports about itself.
    """
    templar = Templar(
        loader=DataLoader(),
        variables={
            "networks": {"internet": {"ip4": configured}},
            "NOD_HOST_IPV4": list(held),
        },
    )
    return templar.template(VARS["NOD_HOST_ADDRESSES"])


def deploys(**variables) -> bool:
    """Whether every condition of the guard holds.

    Args:
        variables: what the guard reads.
    """
    templar = Templar(loader=DataLoader(), variables=variables)
    return all(
        templar.template(_trust_as_template("{{ " + condition + " }}"))
        for task in GUARD
        for condition in task["ansible.builtin.assert"]["that"]
    )


class TestHostAddresses(unittest.TestCase):
    def test_every_public_address_the_host_holds_is_closed(self) -> None:
        self.assertEqual(
            addresses(LOOPBACK, PUBLIC, SECOND), sorted([LOOPBACK, PUBLIC, SECOND])
        )

    def test_an_address_only_the_operator_knows_is_closed_too(self) -> None:
        self.assertEqual(addresses(PUBLIC), [PUBLIC])

    def test_a_network_docker_adds_changes_nothing(self) -> None:
        bridges = ("172.18.0.1", "10.208.4.1", "192.168.105.225")
        self.assertEqual(addresses(PUBLIC, PUBLIC), addresses(PUBLIC, *bridges))

    def test_a_public_address_that_looks_private_is_closed(self) -> None:
        lookalikes = ("172.32.0.1", "192.169.0.1", "100.7.7.7", "11.0.0.1")
        self.assertEqual(addresses(PUBLIC, *lookalikes), sorted([PUBLIC, *lookalikes]))


class TestGuard(unittest.TestCase):
    def test_a_host_behind_the_gate_deploys(self) -> None:
        self.assertTrue(
            deploys(
                NOD_SSO_ENABLED=True,
                NOD_TLS_ENABLED=True,
                NOD_HOST_IPV4=[PUBLIC],
                DOCKER_IN_CONTAINER=False,
            )
        )

    def test_without_the_gate_nothing_deploys(self) -> None:
        self.assertFalse(
            deploys(
                NOD_SSO_ENABLED=False,
                NOD_TLS_ENABLED=True,
                NOD_HOST_IPV4=[PUBLIC],
                DOCKER_IN_CONTAINER=False,
            )
        )

    def test_a_host_that_lists_no_address_is_refused_outside_a_container(self) -> None:
        for nested in (False, True):
            with self.subTest(nested=nested):
                self.assertIs(
                    deploys(
                        NOD_SSO_ENABLED=True,
                        NOD_TLS_ENABLED=True,
                        NOD_HOST_IPV4=[],
                        DOCKER_IN_CONTAINER=nested,
                    ),
                    nested,
                )


if __name__ == "__main__":
    unittest.main()
