from __future__ import annotations

import ipaddress
import re
import unittest

from ._clients import (
    EXPORT_BASE,
    STATE_PATH,
    allowed_clients,
    render,
    shipped_extra,
)

NODES = ["10.0.0.10", "10.0.0.11", "10.0.0.12"]
EXTRA = ["203.0.113.7", "198.51.100.0/24", "2001:db8::/48"]
ADDED = ["203.0.113.7", "198.51.100.42", "2001:db8::5"]
STRANGERS = ["10.0.0.13", "203.0.113.8", "172.17.0.2", "2001:db9::5"]
GANESHA_TOKEN = re.compile(r"(\w+)\s*\{|(\w+)\s*=\s*([^;]+);|(\})")


def _covers(client: str, address: str) -> bool:
    return client == "*" or ipaddress.ip_address(address) in ipaddress.ip_network(
        client
    )


def _ganesha_blocks(rendered: str) -> list[dict]:
    """
    Args:
        rendered: the rendered ganesha.conf.

    Returns:
        One mapping per export with its own options and, under ``CLIENT``, the
        options of its client blocks in file order.
    """
    root: dict = {}
    stack = [root]
    text = re.sub(r"#.*", "", rendered)
    for block, key, value, _ in GANESHA_TOKEN.findall(text):
        if block:
            child: dict = {}
            stack[-1].setdefault(block, []).append(child)
            stack.append(child)
        elif key:
            stack[-1][key] = value.strip()
        else:
            stack.pop()
    return root["EXPORT"]


def ganesha_rights(rendered: str, address: str) -> dict[str, tuple[str, str]]:
    """
    Args:
        rendered: the rendered ganesha.conf.
        address: the address a host reaches the server from.

    Returns:
        Per exported path, ``(Access_Type, Squash)`` of the first client block
        that covers the address, or of the export itself when none does.
    """
    rights = {}
    for export in _ganesha_blocks(rendered):
        granted = next(
            (
                client
                for client in export.get("CLIENT", [])
                if _covers(client["Clients"], address)
            ),
            {},
        )
        merged = {"Access_Type": "None", "Squash": "Root_Squash", **export, **granted}
        rights[export["Path"]] = (merged["Access_Type"], merged["Squash"])
    return rights


def kernel_options(rendered: str, address: str) -> dict[str, set[str]]:
    """
    Args:
        rendered: the rendered /etc/exports.
        address: the address a host reaches the server from.

    Returns:
        Per exported path the address may mount, its export options.
    """
    granted = {}
    for line in rendered.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        path, client, options = re.fullmatch(
            r"(\S+) ([^\s(]+)\(([^)]*)\)", line
        ).groups()
        if _covers(client, address):
            granted[path] = set(options.split(","))
    return granted


class TestAllowedClients(unittest.TestCase):
    def assert_admitted(self, nodes: list[str], extra: list, address: str) -> None:
        clients = allowed_clients(nodes, extra)
        self.assertEqual(
            ganesha_rights(render("ganesha.conf.j2", clients, extra), address),
            {
                EXPORT_BASE: ("RW", "Root_Squash"),
                STATE_PATH: ("RW", "No_Root_Squash"),
            },
        )
        options = kernel_options(render("exports.j2", clients, extra), address)
        self.assertEqual(list(options), [STATE_PATH])
        self.assertLessEqual({"rw", "no_root_squash", "insecure"}, options[STATE_PATH])

    def assert_refused(self, nodes: list[str], extra: list, address: str) -> None:
        clients = allowed_clients(nodes, extra)
        rights = ganesha_rights(render("ganesha.conf.j2", clients, extra), address)
        self.assertEqual(
            {path: access for path, (access, _) in rights.items()},
            {EXPORT_BASE: "None", STATE_PATH: "None"},
        )
        self.assertEqual(
            kernel_options(render("exports.j2", clients, extra), address), {}
        )

    def test_every_node_mounts_with_the_shipped_list(self):
        for nodes in (NODES[:1], NODES):
            for node in nodes:
                with self.subTest(nodes=nodes, node=node):
                    self.assert_admitted(nodes, shipped_extra(), node)

    def test_nobody_but_the_nodes_mounts_with_the_shipped_list(self):
        for nodes in (NODES[:1], NODES):
            for address in ADDED + STRANGERS:
                with self.subTest(nodes=nodes, address=address):
                    self.assert_refused(nodes, shipped_extra(), address)

    def test_nodes_and_added_addresses_mount(self):
        for address in NODES + ADDED:
            with self.subTest(address=address):
                self.assert_admitted(NODES, EXTRA, address)

    def test_an_address_in_neither_list_gets_nothing(self):
        for address in STRANGERS:
            with self.subTest(address=address):
                self.assert_refused(NODES, EXTRA, address)

    def test_a_second_deploy_renders_the_same_configuration(self):
        for template in ("ganesha.conf.j2", "exports.j2"):
            with self.subTest(template=template):
                first, second = (
                    render(template, allowed_clients(NODES, EXTRA), EXTRA)
                    for _ in range(2)
                )
                self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
