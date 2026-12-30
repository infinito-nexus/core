# covers: roles/svc-k3s-member/templates/nftables.conf.j2 roles/svc-k3s-member/vars/main.yml
"""The firewall of a cluster server, asked with real packets.

One server of the cluster stands between its pods and the network. The hosts
are network namespaces, the names of the interfaces are those of flannel, and
the rules of kube-proxy are written out as it writes them. Nothing listens
anywhere: a packet that gets through is refused at once, and one that the
firewall drops is never answered.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-k3s-member"
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
PODS, SERVICES = "10.42.0.0/16", "10.43.0.0/16"
SERVER, PEER, NEIGHBOUR = "192.0.2.1", "192.0.2.2", "192.0.2.50"
VISITED = "192.0.2.101"
POD, BRIDGE, FAR_POD = "10.42.0.5", "10.42.0.1", "10.42.1.5"
CONTAINER, DOCKER = "198.51.100.5", "198.51.100.1"
API_SERVICE, APP_SERVICE = "10.43.0.1", "10.43.0.80"
API = VARS["K3S_API_PORT"]
KUBE_PROXY = f"""\
table ip kube_proxy {{
  chain prerouting {{
    type nat hook prerouting priority dstnat; policy accept;
    ip daddr {API_SERVICE} tcp dport 443 dnat to {SERVER}:{API}
    ip daddr {APP_SERVICE} tcp dport 80 dnat to {POD}:8080
    ip daddr {SERVER} tcp dport 80 dnat to {POD}:8080
  }}
}}
"""
ASK = Path(__file__).with_name("fixtures") / "_ask.py"


def ports(listed: str, **values: list) -> list:
    """
    Args:
        listed: a list of ports as the role writes it.
        values: lists it names that stand in for those of the role.
    """
    return NativeEnvironment().from_string(listed).render({**VARS, **values})


SERVER_PORTS = ports(VARS["K3S_SERVER_PORTS"])


def firewall() -> str:
    """The rules of the role for a cluster of two servers."""
    environment = Environment(
        undefined=StrictUndefined,
        trim_blocks=True,
        autoescape=select_autoescape(default_for_string=False),
    )
    return environment.from_string(
        read_text(str(ROLE / "templates" / "nftables.conf.j2"))
    ).render(
        FIREWALL_TABLE="probe",
        K3S_PEERS={"ipv4": [SERVER, PEER], "ipv6": []},
        K3S_POD_INTERFACES=VARS["K3S_POD_INTERFACES"],
        K3S_SERVER_PORTS=SERVER_PORTS,
        K3S_GUARDED_PORTS={
            protocol: ports(listed, K3S_SERVER_PORTS=SERVER_PORTS)
            for protocol, listed in VARS["K3S_GUARDED_PORTS"].items()
        },
        NETWORK_KUBERNETES_POD_CIDR=PODS,
        NETWORK_KUBERNETES_SERVICE_CIDR=SERVICES,
    )


def run(*argv: str, given: str = "") -> subprocess.CompletedProcess[str]:
    """
    Args:
        argv: the command.
        given: its input.
    """
    return subprocess.run(
        argv, input=given, capture_output=True, text=True, check=False
    )


class TestFirewall(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not (shutil.which("ip") and shutil.which("nft")):
            raise unittest.SkipTest("ip and nft are missing")
        cls.names = {
            host: f"k3s{os.getpid()}{host}"
            for host in ("server", "pod", "far", "container", "outside")
        }
        for name in cls.names.values():
            created = run("ip", "netns", "add", name)
            if created.returncode:
                raise unittest.SkipTest(f"no network namespace: {created.stderr}")
            cls.addClassCleanup(run, "ip", "netns", "del", name)
        server = cls.names["server"]
        for link, address, host, other, way in (
            ("cni0", f"{BRIDGE}/24", "pod", f"{POD}/24", BRIDGE),
            ("flannel-wg", "10.42.1.1/24", "far", f"{FAR_POD}/24", "10.42.1.1"),
            ("docker0", f"{DOCKER}/24", "container", f"{CONTAINER}/24", DOCKER),
            ("eth0", f"{SERVER}/24", "outside", f"{NEIGHBOUR}/24", SERVER),
        ):
            name = cls.names[host]
            peer = ("type", "veth", "peer", "name", "eth0", "netns", name)
            cls.sure("ip", "-n", server, "link", "add", link, *peer)
            for where, device, own in ((server, link, address), (name, "eth0", other)):
                cls.sure("ip", "-n", where, "address", "add", own, "dev", device)
                cls.sure("ip", "-n", where, "link", "set", device, "up")
                cls.sure("ip", "-n", where, "link", "set", "lo", "up")
            cls.sure("ip", "-n", name, "route", "add", "default", "via", way)
        outside = cls.names["outside"]
        cls.sure("ip", "-n", outside, "address", "add", f"{PEER}/24", "dev", "eth0")
        cls.sure("ip", "-n", server, "address", "add", f"{VISITED}/24", "dev", "eth0")
        cls.inside("server", "sysctl", "-q", "-w", "net.ipv4.ip_forward=1")
        with tempfile.NamedTemporaryFile("w", suffix=".conf") as rules:
            rules.write(KUBE_PROXY + firewall())
            rules.flush()
            cls.inside("server", "nft", "-f", rules.name)

    @classmethod
    def sure(cls, *argv: str) -> str:
        done = run(*argv)
        if done.returncode:
            raise AssertionError(f"{' '.join(argv)}: {done.stderr}")
        return done.stdout.strip()

    @classmethod
    def inside(cls, host: str, *argv: str) -> str:
        return cls.sure("ip", "netns", "exec", cls.names[host], *argv)

    def assert_answers(self, expected: str, host: str, *targets: tuple) -> None:
        asked = [f"{address}:{port}" for address, port in targets]
        answers = self.inside(host, sys.executable, str(ASK), *asked).split()
        self.assertEqual(
            dict.fromkeys(asked, expected), dict(zip(asked, answers, strict=True))
        )

    def test_no_pod_reaches_a_port_only_servers_use(self) -> None:
        for host in ("pod", "far"):
            self.assert_answers(
                "dropped",
                host,
                *(
                    (address, port)
                    for address in (SERVER, BRIDGE, PEER)
                    for port in SERVER_PORTS
                ),
            )

    def test_a_pod_reaches_the_api_through_its_service(self) -> None:
        for host in ("pod", "far"):
            self.assert_answers("through", host, (API_SERVICE, 443))

    def test_a_pod_reaches_apps_metrics_and_the_internet(self) -> None:
        self.assert_answers(
            "through",
            "pod",
            (FAR_POD, API),
            (SERVER, 10250),
            (SERVER, 30080),
            (NEIGHBOUR, 443),
        )
        self.assert_answers("through", "far", (APP_SERVICE, 80), (POD, 8080))

    def test_a_docker_container_reaches_no_port_of_any_server(self) -> None:
        self.assert_answers("through", "container", (NEIGHBOUR, 443), (PEER, 443))
        self.assert_answers(
            "dropped",
            "container",
            *(
                (address, port)
                for address in (SERVER, PEER)
                for port in (*SERVER_PORTS, 10250, 30080)
            ),
        )

    def ask_as_the_other_server(self) -> None:
        name = self.names["outside"]
        route = ("ip", "-n", name, "route", "replace", "192.0.2.0/24", "dev", "eth0")
        self.sure(*route, "src", PEER)
        self.addCleanup(self.sure, *route, "src", NEIGHBOUR)

    def test_a_server_reaches_every_port_of_the_other(self) -> None:
        self.ask_as_the_other_server()
        self.assert_answers(
            "through",
            "outside",
            *((SERVER, port) for port in SERVER_PORTS),
            (SERVER, 10250),
        )

    def test_a_pod_behind_the_other_server_finds_only_the_way_in(self) -> None:
        self.ask_as_the_other_server()
        self.assert_answers("through", "outside", (VISITED, 80))
        self.assert_answers(
            "dropped",
            "outside",
            *((VISITED, port) for port in SERVER_PORTS),
            (VISITED, 10250),
            (VISITED, 30080),
        )

    def test_a_neighbour_finds_only_the_way_in(self) -> None:
        self.assert_answers("through", "outside", (SERVER, 80), (SERVER, 22))
        self.assert_answers(
            "dropped",
            "outside",
            *((SERVER, port) for port in SERVER_PORTS),
            (SERVER, 10250),
            (SERVER, 30080),
            (POD, 8080),
            (APP_SERVICE, 80),
            (API_SERVICE, 443),
        )

    def test_a_server_reaches_itself(self) -> None:
        self.assert_answers("through", "server", (SERVER, API), ("127.0.0.1", API))


if __name__ == "__main__":
    unittest.main()
