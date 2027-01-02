from __future__ import annotations

import importlib.util
import ipaddress
import tempfile
import unittest
from pathlib import Path

from cli.administration.inventory.mesh.__main__ import main as mesh_main
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.networks.plan import ula_blocks
from utils.networks.ula import ula_prefix_error

TEST_DIR = Path(PROJECT_ROOT) / "roles" / "svc-net-wireguard" / "tests" / "e2e" / "cli"
MESH_ROLE = "svc-bkp-remote-2-local"
HOSTS = {"I": "wg-1", "II": "wg-2", "III": "wg-3"}


def _module():
    spec = importlib.util.spec_from_file_location(
        "wireguard_cli_test_inventory", TEST_DIR / "inventory.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LayoutOnDisk(unittest.TestCase):
    LAYOUT = "layout/full.yml"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = Path(self._tmp.name)
        pairs = [f"{member}={host}" for member, host in HOSTS.items()]
        argv = [str(TEST_DIR / self.LAYOUT), str(self.work), MESH_ROLE, *pairs]
        self.assertEqual(0, _module().main(argv))

    def _own(self, host: str) -> dict:
        document = load_yaml_any(str(self.work / "host_vars" / f"{host}.yml"))
        return document["applications"]["svc-net-wireguard"]["networks"]


class TestTheFullMeshLayout(LayoutOnDisk, unittest.TestCase):
    def test_no_host_names_a_hub(self):
        for host in HOSTS.values():
            with self.subTest(host=host):
                self.assertNotIn("hub", self._own(host))

    def test_no_host_roams(self):
        for host in HOSTS.values():
            with self.subTest(host=host):
                self.assertNotIn("roaming", self._own(host))


class TestTheHubLayout(LayoutOnDisk, unittest.TestCase):
    LAYOUT = "layout/hub.yml"

    def test_every_host_names_the_container_playing_the_hub(self):
        for host in HOSTS.values():
            with self.subTest(host=host):
                self.assertEqual(HOSTS["I"], self._own(host)["hub"])

    def test_only_the_marked_member_roams(self):
        self.assertTrue(self._own(HOSTS["II"])["roaming"])
        self.assertNotIn("roaming", self._own(HOSTS["III"]))
        self.assertNotIn("roaming", self._own(HOSTS["I"]))

    def test_the_spokes_join_through_the_mesh_role(self):
        document = load_yaml_any(str(self.work / "host_vars" / f"{HOSTS['III']}.yml"))
        self.assertEqual(
            ["gamma"], document["applications"][MESH_ROLE]["networks"]["meshes"]
        )


class TestTheDualOverlayLayout(LayoutOnDisk, unittest.TestCase):
    LAYOUT = "layout/dual-overlay.yml"

    def setUp(self):
        super().setUp()
        password = self.work / ".password"
        password.write_text("dual-overlay-test\n", encoding="utf-8")
        argv = [
            "--inventory",
            str(self.work / "devices.yml"),
            "--host-vars-dir",
            str(self.work / "host_vars"),
            "--vault-password-file",
            str(password),
        ]
        self.assertEqual(0, mesh_main(argv))

    def _document(self, host: str) -> dict:
        return load_yaml_any(str(self.work / "host_vars" / f"{host}.yml"))

    def _interfaces(self, host: str) -> dict[str, dict]:
        return {entry["name"]: entry for entry in self._own(host)["interfaces"]}

    def test_every_host_shares_one_valid_ula_prefix(self):
        prefixes = {
            self._document(host)["NETWORK_ULA_PREFIX"] for host in HOSTS.values()
        }
        self.assertEqual(1, len(prefixes))
        self.assertIsNone(ula_prefix_error(prefixes.pop()))

    def test_every_member_holds_an_ipv6_address_inside_its_meshs_wireguard_block(self):
        prefix = self._document(HOSTS["I"])["NETWORK_ULA_PREFIX"]
        block = ipaddress.IPv6Network(ula_blocks(prefix)["wireguard"])
        for host in HOSTS.values():
            for name, entry in self._interfaces(host).items():
                with self.subTest(host=host, mesh=name):
                    subnet6 = ipaddress.IPv6Network(entry["subnet6"])
                    self.assertTrue(subnet6.subnet_of(block))
                    self.assertIn(ipaddress.IPv6Address(entry["address6"]), subnet6)

    def test_no_two_meshes_share_an_ipv6_subnet(self):
        subnets = [entry["subnet6"] for entry in self._interfaces(HOSTS["I"]).values()]
        self.assertEqual(3, len(set(subnets)))

    def test_the_hub_forwards_each_spoke_in_both_families_into_its_mesh_only(self):
        for name, entry in self._interfaces(HOSTS["I"]).items():
            with self.subTest(mesh=name):
                spokes = [
                    self._interfaces(host)[name]
                    for host in (HOSTS["II"], HOSTS["III"])
                    if name in self._interfaces(host)
                ]
                self.assertEqual(
                    [
                        {
                            "sources": [
                                source
                                for spoke in spokes
                                for source in (
                                    f"{spoke['address']}/32",
                                    f"{spoke['address6']}/128",
                                )
                            ],
                            "ranges": [entry["subnet"], entry["subnet6"]],
                        }
                    ],
                    entry["forwards"],
                )

    def test_a_spoke_carries_no_forwards(self):
        for host in (HOSTS["II"], HOSTS["III"]):
            for name, entry in self._interfaces(host).items():
                with self.subTest(host=host, mesh=name):
                    self.assertNotIn("forwards", entry)
