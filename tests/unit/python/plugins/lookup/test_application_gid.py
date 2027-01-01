# covers: ansible.cfg
import shutil
import tempfile
import unittest
from pathlib import Path

from plugins.lookup.application_gid import LookupModule
from utils.cache.yaml import dump_yaml


class TestApplicationGidLookup(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.roles_dir = str(Path(self.temp_dir) / "roles")
        Path(self.roles_dir).mkdir()

        self.application_ids = [
            "web-app-nextcloud",
            "web-app-moodle",
            "web-app-wordpress",
            "web-app-taiga",
        ]

        for application_id in self.application_ids:
            role_path = str(Path(self.roles_dir) / application_id / "meta")
            Path(role_path).mkdir(parents=True)
            dump_yaml(
                str(Path(role_path) / "services.yml"),
                {application_id: {"title": application_id}},
            )

        self.lookup = LookupModule()

    def tearDown(self):
        shutil.rmtree(self.temp_dir)

    def test_gid_lookup(self):
        expected_order = sorted(self.application_ids)
        for i, application_id in enumerate(expected_order):
            result = self.lookup.run([application_id], roles_dir=self.roles_dir)
            self.assertEqual(result, [10000 + i])

    def test_custom_base_gid(self):
        result = self.lookup.run(
            ["web-app-taiga"],
            roles_dir=self.roles_dir,
            base_gid=20000,
        )
        self.assertEqual(result, [20002])  # 2nd index in sorted list

    def test_a_role_no_single_server_can_run_moves_no_other_number(self):
        before = {
            name: self.lookup.run([name], roles_dir=self.roles_dir)
            for name in self.application_ids
        }
        grown = str(Path(self.temp_dir) / "grown")
        shutil.copytree(self.roles_dir, grown)
        meta = Path(grown) / "svc-dcs-store" / "meta"
        meta.mkdir(parents=True)
        dump_yaml(
            str(meta / "services.yml"),
            {
                "store": {
                    "modes": {"compose": {"enabled": False}, "swarm": {"enabled": True}}
                }
            },
        )
        after = {
            name: self.lookup.run([name], roles_dir=grown)
            for name in self.application_ids
        }
        self.assertEqual(after, before)
        self.assertEqual(
            self.lookup.run(["svc-dcs-store"], roles_dir=grown),
            [10000 + len(self.application_ids)],
        )

    def test_a_role_only_a_kubernetes_cluster_runs_moves_no_other_number(self):
        swarm = str(Path(self.temp_dir) / "swarm")
        shutil.copytree(self.roles_dir, swarm)
        self._add_role(swarm, "svc-dcs-store", swarm=True, kubernetes=False)
        known = [*self.application_ids, "svc-dcs-store"]
        before = {name: self.lookup.run([name], roles_dir=swarm) for name in known}
        grown = str(Path(self.temp_dir) / "grown")
        shutil.copytree(swarm, grown)
        self._add_role(grown, "svc-bkp-cluster", swarm=False, kubernetes=True)
        after = {name: self.lookup.run([name], roles_dir=grown) for name in known}
        self.assertEqual(after, before)
        self.assertEqual(
            self.lookup.run(["svc-bkp-cluster"], roles_dir=grown),
            [10000 + len(known)],
        )

    def _add_role(self, roles_dir, name, **modes):
        meta = Path(roles_dir) / name / "meta"
        meta.mkdir(parents=True)
        switches = {"compose": False, "host": False, **modes}
        dump_yaml(
            str(meta / "services.yml"),
            {
                name.rsplit("-", 1)[-1]: {
                    "modes": {mode: {"enabled": on} for mode, on in switches.items()}
                }
            },
        )

    def test_application_id_not_found(self):
        with self.assertRaises(Exception) as context:
            self.lookup.run(["unknownapp"], roles_dir=self.roles_dir)
        self.assertIn("Application ID 'unknownapp' not found", str(context.exception))


if __name__ == "__main__":
    unittest.main()
