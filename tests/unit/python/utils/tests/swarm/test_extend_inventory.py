# covers: ansible.cfg default.env meta/distros.yml
from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from utils.tests.swarm import deploy as swarm_deploy
from utils.tests.swarm import extend_inventory as ei


class TestBackupLegGating(unittest.TestCase):
    def _groups(self, app_closure: list[str], nfs_closure: list[str]) -> dict:
        def _closure(role: str) -> list[str]:
            return nfs_closure if role == "svc-storage-nfs-server" else app_closure

        with tempfile.TemporaryDirectory() as td:
            inv_path = Path(td) / "devices.yml"
            env = {
                "SWARM_NAME": "t",
                "APP_ID": "svc-registry-docker",
                "INV_PATH": str(inv_path),
            }
            with (
                mock.patch.dict("os.environ", env),
                mock.patch.object(ei, "derive_includes", side_effect=_closure),
                mock.patch.object(ei, "_host_topology", return_value=[]),
                mock.patch.object(ei, "get_role_placement", return_value=""),
            ):
                ei.main()
            return ei.load_yaml_any(str(inv_path))["all"]["children"]

    def test_all_legs_skipped_when_their_inducer_prunes_them(self):
        children = self._groups(["svc-registry-docker"], ["svc-storage-nfs-server"])
        self.assertNotIn("svc-bkp-volume-2-local", children)
        self.assertNotIn("svc-bkp-secrets-2-local", children)
        self.assertNotIn("svc-bkp-nfs-2-local", children)

    def test_app_legs_follow_app_closure(self):
        children = self._groups(
            [
                "svc-registry-docker",
                "svc-bkp-volume-2-local",
                "svc-bkp-secrets-2-local",
            ],
            ["svc-storage-nfs-server"],
        )
        self.assertIn("svc-bkp-volume-2-local", children)
        self.assertIn("svc-bkp-secrets-2-local", children)
        self.assertNotIn("svc-bkp-nfs-2-local", children)

    def test_nfs_leg_follows_nfs_server_closure(self):
        children = self._groups(
            ["svc-registry-docker"],
            ["svc-storage-nfs-server", "svc-bkp-nfs-2-local"],
        )
        self.assertIn("svc-bkp-nfs-2-local", children)
        self.assertNotIn("svc-bkp-volume-2-local", children)


class TestBackupHostNetworkMode(unittest.TestCase):
    def _backup_vars(self, seeded: dict) -> dict:
        with tempfile.TemporaryDirectory() as td:
            inv_path = Path(td) / "devices.yml"
            vars_path = Path(td) / "host_vars" / f"{ei._BACKUP}.yml"
            vars_path.parent.mkdir()
            ei.dump_yaml(str(vars_path), seeded)
            env = {
                "SWARM_NAME": "t",
                "APP_ID": "svc-registry-docker",
                "INV_PATH": str(inv_path),
            }
            with (
                mock.patch.dict("os.environ", env),
                mock.patch.object(ei, "derive_includes", return_value=[]),
                mock.patch.object(ei, "_host_topology", return_value=[]),
                mock.patch.object(ei, "get_role_placement", return_value=""),
            ):
                ei.main()
            return ei.load_yaml_any(str(vars_path))

    def test_manager_network_mode_is_dropped_from_the_backup_copy(self):
        self.assertEqual(
            self._backup_vars({"NETWORK_MODE": "multi", "keep": 1}), {"keep": 1}
        )

    def test_manager_ip_families_are_dropped_from_the_backup_copy(self):
        self.assertEqual(
            self._backup_vars({"NETWORK_IP_FAMILIES": ["ipv6", "ipv4"], "keep": 1}),
            {"keep": 1},
        )

    def test_backup_vars_without_network_mode_stay_untouched(self):
        self.assertEqual(self._backup_vars({"keep": 1}), {"keep": 1})

    def test_a_mode_a_later_mirror_copied_back_is_dropped_again(self):
        with tempfile.TemporaryDirectory() as td:
            vars_path = Path(td) / "host_vars" / f"{ei._BACKUP}.yml"
            vars_path.parent.mkdir()
            ei.dump_yaml(
                str(vars_path),
                {
                    "NETWORK_MODE": "multi",
                    "NETWORK_IP_FAMILIES": ["ipv6", "ipv4"],
                    "keep": 1,
                },
            )

            ei.drop_backup_manager_vars(td)

            self.assertEqual(ei.load_yaml_any(str(vars_path)), {"keep": 1})

    def test_the_backup_deploy_runs_on_host_vars_without_manager_vars(self):
        seen: dict = {}
        with tempfile.TemporaryDirectory() as td:
            vars_path = Path(td) / "host_vars" / f"{ei._BACKUP}.yml"
            vars_path.parent.mkdir()
            ei.dump_yaml(
                str(vars_path),
                {
                    "NETWORK_MODE": "multi",
                    "NETWORK_IP_FAMILIES": ["ipv6", "ipv4"],
                    "keep": 1,
                },
            )

            def deploy(**_kwargs):
                seen.update(ei.load_yaml_any(str(vars_path)))
                return 0

            with mock.patch.object(swarm_deploy, "run_step", side_effect=deploy):
                swarm_deploy.deploy_backup_host(
                    app_id="web-app-meta", inv_dir=td, extras_path="extras.yml"
                )

        self.assertEqual(seen, {"keep": 1})


class TestSandboxWorkerLabelling(unittest.TestCase):
    def _workers(self, kata_enabled: object) -> tuple[str, ...]:
        apps = {"an-app": {"services": {"kata": {"enabled": kata_enabled}}}}
        with mock.patch.object(ei, "applications_for_round", return_value=apps):
            return ei._sandbox_workers("an-app")

    def test_a_sandboxed_app_labels_every_worker(self):
        self.assertEqual(self._workers(True), ei._WORKERS)

    def test_a_plain_app_leaves_one_worker_unlabelled(self):
        self.assertEqual(self._workers(None), ei._WORKERS[-1:])
        self.assertEqual(self._workers(False), ei._WORKERS[-1:])

    def test_an_app_without_a_kata_service_leaves_one_worker(self):
        with mock.patch.object(ei, "applications_for_round", return_value={}):
            self.assertEqual(ei._sandbox_workers("absent"), ei._WORKERS[-1:])


if __name__ == "__main__":
    unittest.main()
