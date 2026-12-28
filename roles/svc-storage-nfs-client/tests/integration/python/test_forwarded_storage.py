from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import jinja2
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-storage-nfs-client"
FRAGMENT = ROLE / "templates" / "nftables.conf.j2"
MESHES = "SVC_STORAGE_NFS_CLIENT_MESH_NAMES"
STORAGE_PORT = "2049"
OTHER_PORT = "2050"
PREFIXES = {
    "container": {"-4": "192.0.2.", "-6": "2001:db8:1::"},
    "server": {"-4": "198.51.100.", "-6": "2001:db8:2::"},
    "spoke": {"-4": "203.0.113.", "-6": "2001:db8:3::"},
}
ON_LINK = {"-4": "/24", "-6": "/64 nodad"}
LISTEN = (
    "import socket, sys, time\n"
    "held = [\n"
    "    socket.create_server(\n"
    "        ('::', int(port)), family=socket.AF_INET6, dualstack_ipv6=True\n"
    "    )\n"
    "    for port in sys.argv[1:]\n"
    "]\n"
    "print('ready', flush=True)\n"
    "time.sleep(300)\n"
)
CONNECT = (
    "import socket, sys\n"
    "socket.create_connection((sys.argv[1], int(sys.argv[2])), 2).close()\n"
)


class TestForwardedStorage(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("nft") is None or shutil.which("ip") is None:
            self.skipTest("needs nft and ip")
        self.names = {
            role: f"nfsfence{os.getpid()}{role}" for role in ("node", *PREFIXES)
        }
        for name in self.names.values():
            created = self._run(["ip", "netns", "add", name])
            if created.returncode != 0:
                self.skipTest(f"no network namespace here: {created.stderr}")
            self.addCleanup(self._run, ["ip", "netns", "del", name])
            self._switch(name, "net.ipv6.conf.default.accept_dad=0")
        for role in PREFIXES:
            self._connect(role)
        self._switch(
            self.names["node"],
            "net.ipv4.ip_forward=1",
            "net.ipv6.conf.all.forwarding=1",
        )
        listener = subprocess.Popen(
            [*self._python("server"), LISTEN, STORAGE_PORT, OTHER_PORT],
            stdout=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(listener.stdout.close)
        self.addCleanup(listener.wait)
        self.addCleanup(listener.kill)
        self.assertEqual(listener.stdout.readline(), "ready\n")

    def _run(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(argv, capture_output=True, text=True, check=False)

    def _must(self, command: str) -> None:
        done = self._run(command.split())
        self.assertEqual(done.returncode, 0, f"{command}: {done.stderr}")

    def _python(self, role: str) -> list[str]:
        return ["ip", "netns", "exec", self.names[role], sys.executable, "-c"]

    def _connect(self, role: str) -> None:
        """
        Args:
            role: the namespace to link with the node; it takes address 2 of
                its prefixes, the node address 1 on a device named like it.
        """
        far, node = self.names[role], self.names["node"]
        self._must(
            f"ip link add uplink netns {far} type veth peer name {role} netns {node}"
        )
        for name, device, host in ((far, "uplink", 2), (node, role, 1)):
            self._must(f"ip -n {name} link set {device} up")
            for family, prefix in PREFIXES[role].items():
                self._must(
                    f"ip {family} -n {name} address add dev {device} "
                    f"{prefix}{host}{ON_LINK[family]}"
                )
        for family, prefix in PREFIXES[role].items():
            self._must(f"ip {family} -n {far} route add default via {prefix}1")

    def _switch(self, name: str, *settings: str) -> None:
        """
        Args:
            name: the namespace that takes the settings.
            settings: kernel settings as key=value.
        """
        done = self._run(["ip", "netns", "exec", name, "sysctl", "-w", *settings])
        if done.returncode != 0:
            self.skipTest(f"{settings} cannot be switched: {done.stderr}")

    def _load(self, interfaces: list[dict[str, str]]) -> None:
        """
        Args:
            interfaces: the mesh interfaces the inventory planned for the node.
        """
        expression = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))[MESHES]
        meshes = (
            NativeEnvironment()
            .from_string(expression)
            .render(lookup=lambda *_: interfaces)
        )
        rendered = (
            jinja2.Environment(
                keep_trailing_newline=True,
                trim_blocks=True,
                autoescape=jinja2.select_autoescape(default_for_string=False),
            )
            .from_string(read_text(str(FRAGMENT)))
            .render({"FIREWALL_TABLE": "infinito_probe", MESHES: meshes})
        )
        with tempfile.NamedTemporaryFile("w", suffix=".conf") as handle:
            handle.write(rendered)
            handle.flush()
            self._must(f"ip netns exec {self.names['node']} nft -f {handle.name}")

    def _reached(self, role: str) -> set[str]:
        """
        Args:
            role: the namespace that opens the connections.

        Returns:
            The server ports that answer on every address of the server.
        """
        addresses = [f"{prefix}2" for prefix in PREFIXES["server"].values()]
        answers = {
            port: {
                self._run([*self._python(role), CONNECT, address, port]).returncode
                for address in addresses
            }
            for port in (STORAGE_PORT, OTHER_PORT)
        }
        for port, codes in answers.items():
            self.assertEqual(len(codes), 1, f"{role} port {port}: {codes}")
        return {port for port, codes in answers.items() if codes == {0}}

    def test_only_storage_nodes_reach_the_storage_through_a_node(self) -> None:
        every_port = {STORAGE_PORT, OTHER_PORT}
        self.assertEqual(self._reached("container"), every_port)
        self.assertEqual(self._reached("spoke"), every_port)
        planned = {"name": "spoke", "address": "203.0.113.1"}
        for interfaces, passes in (
            ([], {OTHER_PORT}),
            ([{"name": "spoke"}], {OTHER_PORT}),
            ([{"name": "container"}, planned], every_port),
        ):
            with self.subTest(interfaces=interfaces):
                self._load(interfaces)
                self.assertEqual(self._reached("node"), every_port)
                self.assertEqual(self._reached("container"), {OTHER_PORT})
                self.assertEqual(self._reached("spoke"), passes)


if __name__ == "__main__":
    unittest.main()
