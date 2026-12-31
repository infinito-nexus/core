from __future__ import annotations

import importlib
import ipaddress
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text

_render = importlib.import_module("roles.web-app-proxmox.tests.unit.python._render")
_build = importlib.import_module(
    "roles.web-app-proxmox.tests.integration.python.test_image_build"
)
ROLE = _render.ROLE
GUEST = _render.PROXMOX["guest"]
ADDRESS = GUEST["address"]
BRIDGE = _render.PROXMOX["workspaces"]["bridge"]
SCRIPT = read_text(str(ROLE / "files" / "shell" / "node-address.sh"))
UNIT = read_text(str(ROLE / "templates" / "node_address.service.j2"))
FIXTURES = ROLE / "tests" / "integration" / "python" / "fixtures"
QEMU = FIXTURES / "image_build" / "qemu" / "system-x86_64.sh"
STOCK_ADDRESS = "10.0.2.15"
LEASES = 16
SENDER = {"ARP": "--arp-ip-src", "IPv4": "--ip-src"}


def _text(path: Path) -> str:
    return path.read_text() if path.exists() else ""  # nocheck: cache-read tempdir


def user_network(command: str) -> tuple[list[str], list[str]]:
    """Args:
        command: a logged QEMU command line.

    Returns:
        The addresses its user network leases and the address every forward
        reaches, both as QEMU resolves them, with its stock first lease where
        the command names none.
    """
    words = shlex.split(command)
    options = [
        option.split("=", 1) for option in words[words.index("-netdev") + 1].split(",")
    ]
    first = next((o[1] for o in options if o[0] == "dhcpstart"), STOCK_ADDRESS)
    start = ipaddress.ip_address(first)
    targets = [
        o[1].rsplit("-", 1)[1].split(":")[0] or first
        for o in options
        if o[0] == "hostfwd"
    ]
    return [str(start + n) for n in range(LEASES)], targets


def run_launcher() -> str:
    """
    Returns:
        The QEMU command line the launcher boots an installed guest with, from
        the environment the role renders.
    """
    environment = dict(
        line.split("=", 1)
        for line in _render.render(_render.ENV, "vm").splitlines()
        if "=" in line
    )
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tools = root / "bin"
        tools.mkdir()
        (tools / "qemu-system-x86_64").symlink_to(QEMU)
        ssh = root / "guest" / "ssh"
        ssh.mkdir(parents=True)
        (root / "guest" / "overlay.qcow2").touch()
        for name in ("id_ed25519", "host_ed25519", "host_ed25519.pub"):
            (ssh / name).write_text("ssh-ed25519 AAAAC3 test\n", encoding="utf-8")
        subprocess.run(
            ["sh", str(ROLE / "files" / "shell" / "proxmox-launcher.sh"), "run"],
            check=True,
            capture_output=True,
            env={
                **{key: value.strip('"') for key, value in environment.items()},
                "PATH": f"{tools}:{os.environ['PATH']}",
                "PROXMOX_GUEST_DIR": str(root / "guest"),
                "PROXMOX_GUEST_BASE_DIR": str(root / "base"),
                "FAKE_LOG": str(root / "log"),
            },
        )
        return _text(root / "log")


class Node:
    """A scratch Proxmox VE node whose bridge rules the deploy sets."""

    def __init__(self, test: unittest.TestCase):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "etc" / "systemd" / "system").mkdir(parents=True)
        self.rules = self.root / "rules"
        self.log = self.root / "log"
        self.tools = self.root / "bin"
        self.tools.mkdir()
        for name in ("ebtables", "systemctl"):
            (self.tools / name).symlink_to(FIXTURES / "node_address" / f"{name}.sh")

    def deploy(self, address: str = ADDRESS) -> subprocess.CompletedProcess[str]:
        """Args:
            address: address the role reserves for the node.

        Returns:
            The outcome of the role's script with the unit the role renders.
        """
        unit = (
            Environment(
                undefined=StrictUndefined,
                trim_blocks=True,
                autoescape=select_autoescape(default_for_string=False),
            )
            .from_string(UNIT)
            .render(
                PROXMOX_GUEST={**GUEST, "address": address},
                PROXMOX_WORKSPACES=_render.PROXMOX["workspaces"],
            )
        )
        return subprocess.run(
            ["sh", "-s"],
            input=SCRIPT.replace("/etc/", "$FAKE_ROOT/etc/"),
            capture_output=True,
            text=True,
            check=False,
            env={
                "PATH": f"{self.tools}:{os.environ['PATH']}",
                "PROXMOX_NODE_ADDRESS": address,
                "PROXMOX_NODE_ADDRESS_UNIT": unit,
                "FAKE_ROOT": str(self.root),
                "FAKE_RULES": str(self.rules),
                "FAKE_LOG": str(self.log),
            },
        )

    def passes(self, protocol: str, sender: str, bridge: str = BRIDGE) -> bool:
        """Args:
            protocol: ``ARP`` or ``IPv4``.
            sender: sender address in the frame.
            bridge: bridge whose port receives the frame.

        Returns:
            Whether the loaded rules let the frame onto the bridge.
        """
        frame = {"-p": protocol, "--logical-in": bridge, SENDER[protocol]: sender}
        for rule in _text(self.rules).splitlines():
            words = shlex.split(rule)
            options = dict(zip(words[::2], words[1::2], strict=True))
            if options.pop("-j") == "DROP" and options.items() <= frame.items():
                return False
        return True


class TestNodeAddress(unittest.TestCase):
    def test_no_vm_leases_the_address_the_forwards_reach(self):
        leases, targets = user_network(run_launcher())
        self.assertEqual(len(targets), 2)
        self.assertEqual(set(targets) & set(leases), set())

    def test_the_forwards_reach_the_address_the_installer_leases(self):
        build = _build.run_build(
            _build.LAUNCHER, _build.ISO_BYTES, _build.TestImageBuild.PIN
        )
        installer = next(
            line for line in build.log.splitlines() if line.startswith("qemu ")
        )
        leased, _ = user_network(installer)
        _, targets = user_network(run_launcher())
        self.assertEqual(set(targets), {leased[0]})

    def test_the_bridge_takes_the_node_address_from_no_vm(self):
        node = Node(self)
        for protocol in SENDER:
            self.assertTrue(node.passes(protocol, ADDRESS))
        first = node.deploy()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("[CHANGED]", first.stdout)
        for protocol in SENDER:
            self.assertFalse(node.passes(protocol, ADDRESS), protocol)
            self.assertTrue(node.passes(protocol, GUEST["dhcp_start"]), protocol)
            self.assertTrue(node.passes(protocol, ADDRESS, "fwbr100i0"), protocol)

    def test_a_second_deploy_changes_nothing(self):
        node = Node(self)
        node.deploy()
        rules = _text(node.rules)
        second = node.deploy()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertNotIn("[CHANGED]", second.stdout)
        self.assertEqual(_text(node.rules), rules)

    def test_a_deploy_restores_a_removed_rule_once(self):
        node = Node(self)
        node.deploy()
        rules = _text(node.rules)
        node.rules.write_text(rules.splitlines()[0] + "\n", encoding="utf-8")
        self.assertIn("[CHANGED]", node.deploy().stdout)
        self.assertEqual(_text(node.rules), rules)

    def test_a_new_address_replaces_the_rules_of_the_old_one(self):
        node = Node(self)
        node.deploy()
        moved = node.deploy("10.0.2.16")
        self.assertEqual(moved.returncode, 0, moved.stderr)
        self.assertFalse(node.passes("ARP", "10.0.2.16"))
        self.assertTrue(node.passes("ARP", ADDRESS))


if __name__ == "__main__":
    unittest.main()
