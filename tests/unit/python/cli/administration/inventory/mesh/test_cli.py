# covers: ansible.cfg group_vars/all/** inventories/development/wireguard.yml
from __future__ import annotations

import contextlib
import copy
import io
import ipaddress
import tempfile
import unittest
from pathlib import Path

from cli.administration.inventory.mesh.__main__ import main
from cli.administration.inventory.mesh.keys import generate_private_key, public_key_of
from cli.administration.inventory.ruamel_io import dump_document, load_document
from utils.cache.yaml import dump_yaml
from utils.networks.mesh import APPLICATION_ID, INTERFACES_KEY, ROAMING_KEY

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

    def _hub_endpoint_seen_by(self, spoke: str) -> str:
        return next(
            peer["endpoint"]
            for entry in interface_entries(self.host_vars, spoke)
            if entry["name"] == "swarm"
            for peer in entry["peers"]
            if peer["host"] == "swarm-mgr-01"
        )

    def test_a_rerun_without_endpoint_keeps_the_stored_one(self):
        argv = self._argv("--endpoint", "swarm-mgr-01=192.0.2.1")
        self.assertEqual(main(argv), 0)
        self.assertEqual(main(self._argv()), 0)
        for spoke in ("swarm-wrk-01", "swarm-wrk-02"):
            with self.subTest(spoke=spoke):
                self.assertEqual("192.0.2.1", self._hub_endpoint_seen_by(spoke))

    def test_a_new_endpoint_replaces_the_stored_one(self):
        self.assertEqual(main(self._argv("--endpoint", "swarm-mgr-01=192.0.2.1")), 0)
        self.assertEqual(main(self._argv("--endpoint", "swarm-mgr-01=192.0.2.2")), 0)
        self.assertEqual("192.0.2.2", self._hub_endpoint_seen_by("swarm-wrk-01"))

    def _diverge_one_copy(self, replacement: str) -> None:
        self.assertEqual(main(self._argv("--endpoint", "swarm-mgr-01=192.0.2.1")), 0)
        path = self.host_vars / "swarm-wrk-02.yml"
        path.write_text(
            self._text("swarm-wrk-02").replace("192.0.2.1", replacement),
            encoding="utf-8",
        )

    def test_conflicting_stored_endpoints_are_refused_without_an_override(self):
        self._diverge_one_copy("192.0.2.9")
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(main(self._argv()), 1)
        self.assertIn("swarm-mgr-01", stderr.getvalue())
        self.assertIn("swarm", stderr.getvalue())

    def test_a_half_finished_reset_to_the_hostname_is_refused(self):
        self._diverge_one_copy("swarm-mgr-01")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(self._argv()), 1)

    def test_an_explicit_endpoint_settles_conflicting_stored_copies(self):
        self._diverge_one_copy("192.0.2.9")
        self.assertEqual(main(self._argv("--endpoint", "swarm-mgr-01=192.0.2.2")), 0)
        for spoke in ("swarm-wrk-01", "swarm-wrk-02"):
            with self.subTest(spoke=spoke):
                self.assertEqual("192.0.2.2", self._hub_endpoint_seen_by(spoke))

    def _add_peer_copy(self, host: str, peer_host: str, endpoint: str) -> None:
        path = self.host_vars / f"{host}.yml"
        document = load_document(path)
        listed = document["applications"][APPLICATION_ID]["networks"][INTERFACES_KEY]
        entry = next(item for item in listed if item["name"] == "swarm")
        entry["peers"].append({"host": peer_host, "endpoint": endpoint})
        dump_document(path, document)

    def _mark_roaming(self, host: str) -> None:
        path = self.host_vars / f"{host}.yml"
        document = load_document(path)
        document["applications"][APPLICATION_ID]["networks"][ROAMING_KEY] = True
        dump_document(path, document)

    def test_conflicting_copies_of_a_departed_peer_do_not_block_a_rerun(self):
        self.assertEqual(main(self._argv()), 0)
        self._add_peer_copy("swarm-wrk-01", "swarm-gone-01", "192.0.2.7")
        self._add_peer_copy("swarm-wrk-02", "swarm-gone-01", "192.0.2.8")

        self.assertEqual(main(self._argv()), 0)
        for spoke in ("swarm-wrk-01", "swarm-wrk-02"):
            with self.subTest(spoke=spoke):
                self.assertNotIn("swarm-gone-01", self._text(spoke))

    def test_conflicting_copies_of_a_spoke_turned_roaming_do_not_block_a_rerun(
        self,
    ):
        self.assertEqual(main(self._argv()), 0)
        self._add_peer_copy("swarm-wrk-01", "swarm-wrk-02", "192.0.2.5")
        self._mark_roaming("swarm-wrk-02")

        self.assertEqual(main(self._argv()), 0)
        hub_view = next(
            peer
            for entry in interface_entries(self.host_vars, "swarm-mgr-01")
            if entry["name"] == "swarm"
            for peer in entry["peers"]
            if peer["host"] == "swarm-wrk-02"
        )
        self.assertNotIn("endpoint", hub_view)

    def test_a_former_members_snapshot_does_not_restore_an_old_endpoint(self):
        self.assertEqual(main(self._argv("--endpoint", "swarm-mgr-01=192.0.2.1")), 0)
        snapshot = self._text("swarm-wrk-01")
        self.assertEqual(main(self._argv("--endpoint", "swarm-mgr-01=192.0.2.2")), 0)
        self.assertNotIn("swarm", self._mesh_names("swarm-bkp-01"))
        (self.host_vars / "swarm-bkp-01.yml").write_text(
            snapshot.replace("host: swarm-wrk-01", "host: swarm-bkp-01"),
            encoding="utf-8",
        )

        self.assertEqual(main(self._argv("--mesh", "swarm")), 0)
        self.assertEqual("192.0.2.2", self._hub_endpoint_seen_by("swarm-wrk-01"))

    def test_a_broken_key_outside_the_planned_mesh_does_not_block_it(self):
        self.assertEqual(main(self._argv()), 0)
        stored = interface_entries(self.host_vars, "nfs-server")[0]["public_key"]
        foreign = public_key_of(generate_private_key())
        (self.host_vars / "nfs-server.yml").write_text(
            self._text("nfs-server").replace(stored, foreign), encoding="utf-8"
        )

        self.assertEqual(main(self._argv("--mesh", "swarm")), 0)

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

    def _refused_run(self, *extra: str) -> str:
        before = {host: self._text(host) for host in HOSTS}
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(main(self._argv(*extra)), 1)
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertEqual(self._text(host), before[host])
        return stderr.getvalue()

    def test_a_public_key_of_another_keypair_is_refused_before_writing(self):
        self.assertEqual(main(self._argv()), 0)
        stored = interface_entries(self.host_vars, "swarm-wrk-01")[0]["public_key"]
        foreign = public_key_of(generate_private_key())
        path = self.host_vars / "swarm-wrk-01.yml"
        path.write_text(
            self._text("swarm-wrk-01").replace(stored, foreign), encoding="utf-8"
        )

        error = self._refused_run()
        self.assertIn("swarm-wrk-01", error)
        self.assertNotIn(foreign, error)

    def test_an_undecryptable_private_key_is_refused_before_writing(self):
        self.assertEqual(main(self._argv()), 0)
        wrong = self.vault_file.with_name(".wrong")
        wrong.write_text("not-the-password\n", encoding="utf-8")

        error = self._refused_run("--host-vault-password-file", f"swarm-wrk-01={wrong}")
        self.assertIn("swarm-wrk-01", error)
