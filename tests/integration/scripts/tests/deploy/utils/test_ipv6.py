"""The checks of a flavor switch: no IPv6 left behind, IPv4 subnets kept."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

HELPER = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "utils" / "ipv6.sh"

DOCKER = """\
#!/bin/sh
case "$1 $2" in
"exec "*) shift 2; exec "$@" ;;
"network ls") echo n1 ;;
"network inspect") cat "${NETWORKS}" ;;
"ps --quiet") echo c1 ;;
"inspect --format") cat "${CONTAINERS}" ;;
*) exit 9 ;;
esac
"""

LEGACY_NETWORKS = (
    "bridge bridge ipv6=false 172.17.0.0/16\n"
    "docker_gwbridge bridge ipv6=false 172.18.0.0/16\n"
    "web-app-matomo overlay ipv6=false 10.192.4.0/24\n"
)
LEGACY_CONTAINERS = "/matomo_matomo.1.x \n/openresty \n"


class _FakeDockerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        docker = bin_dir / "docker"
        docker.write_text(DOCKER)
        docker.chmod(0o755)
        self.env = {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "NETWORKS": str(self.root / "networks"),
            "CONTAINERS": str(self.root / "containers"),
            "BASH_ENV": "",
        }

    def _tool(self, name: str, body: str) -> None:
        tool = self.root / "bin" / name
        tool.write_text(f"#!/bin/sh\n{body}\n")
        tool.chmod(0o755)


class Ipv6AbsentTests(_FakeDockerTestCase):
    def _absent(self, networks: str, containers: str) -> subprocess.CompletedProcess:
        (self.root / "networks").write_text(networks)
        (self.root / "containers").write_text(containers)
        return subprocess.run(
            ["bash", "-c", f'. "{HELPER}"; ipv6_absent manager-1'],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_a_legacy_node_passes_and_prints_what_it_read(self):
        result = self._absent(LEGACY_NETWORKS, LEGACY_CONTAINERS)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("web-app-matomo overlay ipv6=false", result.stdout)
        self.assertIn("/openresty", result.stdout)

    def test_a_dual_stack_network_fails(self):
        result = self._absent(
            LEGACY_NETWORKS
            + "docker_gwbridge bridge ipv6=true 172.18.0.0/16 fd3f:6fa1:8374:f000::/64\n",
            LEGACY_CONTAINERS,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("docker_gwbridge bridge ipv6=true", result.stderr)
        self.assertIn("manager-1 still enable IPv6", result.stderr)

    def test_a_container_with_an_ipv6_address_fails(self):
        result = self._absent(
            LEGACY_NETWORKS, LEGACY_CONTAINERS + "/matomo_db.1.y fd3f:6fa1:8374:4::5\n"
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("/matomo_db.1.y fd3f:6fa1:8374:4::5", result.stderr)
        self.assertIn("manager-1 still hold an IPv6 address", result.stderr)


class Ipv6InnerDockerdTests(_FakeDockerTestCase):
    def _inner_dockerd(self) -> int:
        return subprocess.run(
            ["/bin/bash", "-c", f'. "{HELPER}"; ipv6_inner_dockerd manager-1'],
            env={**self.env, "PATH": str(self.root / "bin")},
            check=False,
        ).returncode

    def test_an_installed_dockerd_counts_even_when_it_is_down(self):
        (self.root / "bin" / "sh").symlink_to("/bin/sh")
        self._tool("dockerd", "exit 1")
        self.assertEqual(self._inner_dockerd(), 0)

    def test_a_host_without_dockerd_is_told_apart(self):
        (self.root / "bin" / "sh").symlink_to("/bin/sh")
        self.assertNotEqual(self._inner_dockerd(), 0)


class Ipv6ListenersTests(_FakeDockerTestCase):
    def _listeners(
        self, containers: str, held: int | None
    ) -> subprocess.CompletedProcess:
        (self.root / "containers").write_text(containers)
        self._tool("grep", "exit 2" if held is None else f"echo {held}")
        return subprocess.run(
            ["bash", "-c", f'. "{HELPER}"; ipv6_listeners manager-1'],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_only_containers_with_ipv6_on_and_an_address_are_read(self):
        pid = os.getpid()
        result = self._listeners(
            f"/matomo {pid} ipv6_off= fd3f:6fa1:8374:4::3\n"
            f"/openclaw {pid} ipv6_off=1 fd3f:6fa1:8374:4::4\n"
            f"/mariadb {pid} ipv6_off= invalid IP\n",
            held=0,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            {line.split()[0] for line in result.stdout.splitlines()}, {"matomo"}
        )
        self.assertEqual(result.stderr, "[ipv6-off] openclaw holds 0 IPv6 addresses\n")

    def test_a_container_that_holds_an_address_with_ipv6_off_fails(self):
        pid = os.getpid()
        result = self._listeners(
            f"/openclaw {pid} ipv6_off=1 fd3f:6fa1:8374:4::4\n"
            f"/matomo {pid} ipv6_off= fd3f:6fa1:8374:4::3\n",
            held=40,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("openclaw holds 40 IPv6 addresses", result.stderr)
        self.assertIn("matomo tcp", result.stdout)

    def test_a_container_that_stopped_before_the_count_passes(self):
        result = self._listeners("/openclaw 0 ipv6_off=1 invalid IP\n", held=None)
        self.assertEqual(result.returncode, 0, result.stderr)


class Ipv6FirewallTests(_FakeDockerTestCase):
    def _firewall(
        self, nftables: bool, forwarding: str, policy: str
    ) -> subprocess.CompletedProcess:
        self._tool("nft", "echo 'table ip6 docker-bridges {'" if nftables else "exit 1")
        self._tool("sysctl", f'echo "$1 = {forwarding}"')
        self._tool("ip6tables", f"echo '-P FORWARD {policy}'")
        return subprocess.run(
            ["bash", "-c", f'. "{HELPER}"; ipv6_firewall manager-1'],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_a_forwarding_host_that_drops_foreign_traffic_passes(self):
        result = self._firewall(nftables=False, forwarding="1", policy="DROP")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("net.ipv6.conf.all.forwarding = 1", result.stdout)
        self.assertIn("-P FORWARD DROP", result.stdout)

    def test_a_forwarding_host_that_accepts_foreign_traffic_fails(self):
        result = self._firewall(nftables=False, forwarding="1", policy="ACCEPT")
        self.assertEqual(result.returncode, 1)
        self.assertIn("-P FORWARD ACCEPT", result.stdout)
        self.assertIn("manager-1 forwards IPv6 between any two", result.stderr)

    def test_a_host_that_does_not_forward_passes(self):
        result = self._firewall(nftables=False, forwarding="0", policy="ACCEPT")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_nftables_backend_has_no_forward_policy_to_check(self):
        result = self._firewall(nftables=True, forwarding="1", policy="ACCEPT")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("table ip6 docker-bridges", result.stdout)
        self.assertNotIn("FORWARD", result.stdout)


class Ipv4SubnetsTests(unittest.TestCase):
    def _subnets(self, networks: str) -> str:
        return subprocess.run(
            ["bash", "-c", f'. "{HELPER}"; ipv4_subnets'],
            input=networks,
            env={"PATH": "/usr/bin:/bin", "BASH_ENV": ""},
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def test_both_flavors_of_a_network_keep_the_same_ipv4_line(self):
        legacy = "web-app-matomo 10.192.4.0/24 \nbridge 172.17.0.0/16 \nnone \n"
        standard = (
            "none \n"
            "web-app-matomo fd3f:6fa1:8374:4::/64 10.192.4.0/24 \n"
            "bridge 172.17.0.0/16 \n"
        )
        self.assertEqual(
            self._subnets(legacy),
            "bridge 172.17.0.0/16\nnone\nweb-app-matomo 10.192.4.0/24\n",
        )
        self.assertEqual(self._subnets(standard), self._subnets(legacy))

    def test_a_moved_ipv4_subnet_changes_the_line(self):
        self.assertNotEqual(
            self._subnets("web-app-matomo 10.192.4.0/24 \n"),
            self._subnets("web-app-matomo 10.192.5.0/24 fd3f:6fa1:8374:4::/64 \n"),
        )


if __name__ == "__main__":
    unittest.main()
