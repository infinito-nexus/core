from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import dump_yaml, load_yaml_any

TEST_DIR = Path(PROJECT_ROOT) / "roles" / "svc-net-wireguard" / "files" / "test"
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


class TestTheProviderArgument(unittest.TestCase):
    PROFILE: ClassVar[dict] = {"enabled": True, "dns": ["10.64.0.1"]}
    CREDENTIALS: ClassVar[dict] = {
        "provider_private_key": "key",
        "provider_preshared_key": "",
    }

    def _write(self, provider: bool) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name)
        pairs = [f"{member}={host}" for member, host in HOSTS.items()]
        if provider:
            dump_yaml(
                work / "provider.yml",
                {
                    "member": "II",
                    "profile": self.PROFILE,
                    "credentials": self.CREDENTIALS,
                },
            )
            pairs.insert(1, f"provider={work / 'provider.yml'}")
        argv = [str(TEST_DIR / "layout" / "hub.yml"), str(work), MESH_ROLE, *pairs]
        self.assertEqual(0, _module().main(argv))
        return work

    def _own(self, work: Path, host: str) -> dict:
        document = load_yaml_any(str(work / "host_vars" / f"{host}.yml"))
        return document["applications"]["svc-net-wireguard"]

    def test_only_the_named_member_gets_the_profile_and_its_credentials(self):
        work = self._write(provider=True)
        own = self._own(work, HOSTS["II"])
        self.assertEqual(self.PROFILE, own["networks"]["provider"])
        self.assertEqual(self.CREDENTIALS, own["secrets"]["credentials"])
        for member in ("I", "III"):
            with self.subTest(member=member):
                self.assertNotIn("provider", self._own(work, HOSTS[member])["networks"])
        self.assertFalse((work / "host_vars" / "provider.yml").exists())

    def test_without_the_argument_no_host_gets_a_profile(self):
        work = self._write(provider=False)
        for host in HOSTS.values():
            with self.subTest(host=host):
                self.assertNotIn("provider", self._own(work, host)["networks"])
                self.assertNotIn("secrets", self._own(work, host))
