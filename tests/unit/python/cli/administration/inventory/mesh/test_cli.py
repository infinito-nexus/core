from __future__ import annotations

import copy
import ipaddress
import tempfile
import unittest
from pathlib import Path

from cli.administration.inventory.mesh.__main__ import main
from utils.cache.yaml import dump_yaml

from .test_write import (
    BACKUP_INVENTORY,
    CLUSTER_INVENTORY,
    HOSTS,
    LAYOUT,
    VAULT_PASSWORD,
    interface_entries,
    layout_applications,
)

CONTROLLER = "deploy-controller"
ULA = "fd12:3456:789a::/48"
SWARM_HOSTS = ("swarm-mgr-01", "swarm-wrk-01", "swarm-wrk-02")


class TestMeshCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.host_vars = root / "host_vars"
        self.host_vars.mkdir()
        layout = layout_applications(LAYOUT)
        for host in HOSTS:
            dump_yaml(str(self.host_vars / f"{host}.yml"), {"applications": layout})
        self.cluster = root / "devices.yml"
        self.cluster.write_text(CLUSTER_INVENTORY, encoding="utf-8")
        self.backup = root / "backup.yml"
        self.backup.write_text(BACKUP_INVENTORY, encoding="utf-8")
        self.vault_file = root / ".password"
        self.vault_file.write_text(VAULT_PASSWORD, encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def _text(self, host: str) -> str:
        path = self.host_vars / f"{host}.yml"
        return path.read_text(encoding="utf-8")  # nocheck: cache-read

    def _argv(self, *extra: str) -> list[str]:
        return [
            "--inventory",
            str(self.cluster),
            "--inventory",
            str(self.backup),
            "--host-vars-dir",
            str(self.host_vars),
            "--vault-password-file",
            str(self.vault_file),
            *extra,
        ]

    def _mesh_names(self, host: str) -> list[str]:
        return sorted(
            entry["name"] for entry in interface_entries(self.host_vars, host)
        )

    def test_one_invocation_writes_every_member(self):
        self.assertEqual(main(self._argv()), 0)
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertIn("$ANSIBLE_VAULT", self._text(host))

    def test_a_missing_host_vars_dir_fails_rather_than_writing_nothing(self):
        argv = self._argv()
        argv[argv.index("--host-vars-dir") + 1] = str(self.host_vars / "absent")
        self.assertEqual(main(argv), 1)

    def test_an_unknown_mesh_name_fails(self):
        self.assertEqual(main(self._argv("--mesh", "no-such-mesh")), 1)

    def test_restricting_to_one_mesh_leaves_the_other_unwritten(self):
        self.assertEqual(main(self._argv("--mesh", "swarm")), 0)
        self.assertEqual([], self._mesh_names("nfs-server"))

    def test_the_controller_is_pruned_although_no_group_holds_it(self):
        argv = self._argv("--controller", CONTROLLER, "--controller-mesh", "swarm")
        self.assertEqual(main(argv), 0)
        (self.host_vars / f"{CONTROLLER}.yml").write_text(
            self._text("swarm-mgr-01"), encoding="utf-8"
        )

        self.assertEqual(main(argv), 0)
        self.assertEqual(["swarm"], self._mesh_names(CONTROLLER))

    def test_the_controller_joins_the_first_declared_mesh_by_default(self):
        self.assertEqual(main(self._argv("--controller", CONTROLLER)), 0)
        self.assertEqual(["swarm"], self._mesh_names(CONTROLLER))

    def test_a_host_vars_tree_without_declarations_fails(self):
        for host in HOSTS:
            (self.host_vars / f"{host}.yml").write_text("---\n", encoding="utf-8")
        self.assertEqual(main(self._argv()), 1)

    def _dual(self, *prefixed: str) -> None:
        layout = copy.deepcopy(layout_applications(LAYOUT))
        for mesh in layout["svc-net-wireguard"]["networks"]["meshes"]:
            mesh["overlay"] = "dual"
        for host in HOSTS:
            document: dict = {"applications": layout}
            if host in prefixed:
                document["NETWORK_ULA_PREFIX"] = ULA
            dump_yaml(str(self.host_vars / f"{host}.yml"), document)

    def test_a_dual_overlay_before_the_inventory_is_provisioned_writes_nothing(self):
        self._dual(*HOSTS[1:])
        self.assertEqual(main(self._argv()), 1)
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertNotIn("$ANSIBLE_VAULT", self._text(host))

    def test_a_dual_overlay_addresses_every_member_in_both_families(self):
        self._dual(*HOSTS)
        self.assertEqual(main(self._argv("--controller", CONTROLLER)), 0)
        for host in (*HOSTS, CONTROLLER):
            for entry in interface_entries(self.host_vars, host):
                with self.subTest(host=host, mesh=entry["name"]):
                    self.assertIn(
                        ipaddress.IPv6Address(entry["address6"]),
                        ipaddress.IPv6Network(entry["subnet6"]),
                    )

    def test_a_controller_mesh_nobody_declared_fails(self):
        argv = self._argv("--controller", CONTROLLER, "--controller-mesh", "absent")
        self.assertEqual(main(argv), 1)

    def test_an_endpoint_replaces_the_hostname_peers_dial(self):
        argv = self._argv("--endpoint", "swarm-mgr-01=192.168.244.10")
        self.assertEqual(main(argv), 0)
        text = self._text("swarm-wrk-01")
        self.assertIn("endpoint: 192.168.244.10", text)
        self.assertIn("host: swarm-mgr-01", text)

    def test_a_host_without_an_endpoint_is_dialled_by_name(self):
        self.assertEqual(main(self._argv()), 0)
        self.assertIn("endpoint: swarm-mgr-01", self._text("swarm-wrk-01"))

    def test_a_malformed_endpoint_aborts(self):
        with self.assertRaises(SystemExit):
            main(self._argv("--endpoint", "swarm-mgr-01"))

    def test_a_rerun_keeps_the_controller_key_too(self):
        argv = self._argv("--controller", CONTROLLER, "--controller-mesh", "swarm")
        self.assertEqual(main(argv), 0)
        before = self._text(CONTROLLER)

        self.assertEqual(main(argv), 0)
        self.assertEqual(self._text(CONTROLLER), before)

    def test_a_rotation_gives_a_host_one_key_across_every_mesh(self):
        self.assertEqual(main(self._argv()), 0)
        self.assertEqual(main(self._argv("--rotate")), 0)

        own = [
            entry["public_key"]
            for entry in interface_entries(self.host_vars, "swarm-mgr-01")
        ]
        spoke_peers = [
            peer["public_key"]
            for entry in interface_entries(self.host_vars, "swarm-wrk-01")
            for peer in entry["peers"]
        ]

        self.assertEqual(2, len(own))
        self.assertEqual(1, len(set(own)))
        self.assertIn(own[0], spoke_peers)

    def _address(self, host: str, mesh_name: str) -> str:
        return next(
            entry["address"]
            for entry in interface_entries(self.host_vars, host)
            if entry["name"] == mesh_name
        )

    def test_growing_the_cluster_leaves_every_member_on_its_address(self):
        self.assertEqual(main(self._argv()), 0)
        before = {host: self._address(host, "swarm") for host in SWARM_HOSTS}

        dump_yaml(
            str(self.host_vars / "alpha-wrk-00.yml"),
            {"applications": layout_applications(LAYOUT)},
        )
        self.cluster.write_text(
            CLUSTER_INVENTORY.replace(
                "        swarm-wrk-01: {}",
                "        alpha-wrk-00: {}\n        swarm-wrk-01: {}",
            ),
            encoding="utf-8",
        )
        self.assertEqual(main(self._argv()), 0)

        for host, address in before.items():
            with self.subTest(host=host):
                self.assertEqual(self._address(host, "swarm"), address)
        self.assertNotIn(self._address("alpha-wrk-00", "swarm"), set(before.values()))

    def test_a_rotation_leaves_every_member_on_its_address(self):
        self.assertEqual(main(self._argv()), 0)
        before = {host: self._address(host, "swarm") for host in SWARM_HOSTS}
        self.assertEqual(main(self._argv("--rotate")), 0)
        for host, address in before.items():
            with self.subTest(host=host):
                self.assertEqual(self._address(host, "swarm"), address)

    def test_a_rerun_is_a_no_op(self):
        self.assertEqual(main(self._argv()), 0)
        before = {host: self._text(host) for host in HOSTS}
        self.assertEqual(main(self._argv()), 0)
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertEqual(self._text(host), before[host])
