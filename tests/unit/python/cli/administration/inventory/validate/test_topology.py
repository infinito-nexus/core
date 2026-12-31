# covers: group_vars/all/00_general.yml roles/**
import shutil
import tempfile
import unittest
from pathlib import Path

from cli.administration.inventory.validate.topology import (
    validate_kubernetes_roles,
    validate_kubernetes_topology,
    validate_swarm_topology,
)
from utils.cache.yaml import dump_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE


class TestValidateSwarmTopology(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.test_dir, True)

    def fresh_dir(self):
        self.test_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.test_dir, True)

    def write(self, groups, name="devices.yml"):
        content = {
            "all": {
                "children": {
                    group: {"hosts": dict.fromkeys(hosts)}
                    for group, hosts in groups.items()
                }
            }
        }
        dump_yaml(str(Path(self.test_dir) / name), content)

    def managers(self, count):
        self.fresh_dir()
        hosts = [f"m{i}" for i in range(count)]
        self.write({"svc-swarm-manager": hosts, "svc-swarm-node": hosts})
        return validate_swarm_topology(self.test_dir)

    def test_valid_manager_counts(self):
        for count in (0, 1, 3, 5):
            with self.subTest(count=count):
                self.assertEqual(self.managers(count), [])

    def test_even_manager_counts_fail(self):
        for count in (2, 4):
            with self.subTest(count=count):
                errors = self.managers(count)
                self.assertEqual(len(errors), 1)
                self.assertIn("svc-swarm-manager", errors[0])
                self.assertIn(str(count), errors[0])

    def test_nodes_without_manager_fail(self):
        self.write({"svc-swarm-node": ["n1", "n2"]})
        errors = validate_swarm_topology(self.test_dir)
        self.assertEqual(len(errors), 1)
        self.assertIn("svc-swarm-manager", errors[0])

    def test_a_single_node_inventory_is_compose_and_needs_no_manager(self):
        self.write(
            {
                "svc-swarm-node": ["localhost"],
                "svc-dcs-etcd": ["localhost"],
                "svc-db-postgres": ["localhost"],
            }
        )
        self.assertEqual(validate_swarm_topology(self.test_dir), [])

    def test_hosts_merge_across_files(self):
        self.write({"svc-swarm-manager": ["m0", "m1"]}, "a.yml")
        self.write({"svc-swarm-manager": ["m2"]}, "b.yml")
        self.assertEqual(validate_swarm_topology(self.test_dir), [])

    def test_engine_host_outside_swarm_node_fails(self):
        self.write(
            {
                "svc-swarm-manager": ["m0", "m1", "m2"],
                "svc-swarm-node": ["m0", "m1", "m2"],
                "svc-db-postgres": ["m0", "m1", "outsider"],
            }
        )
        errors = validate_swarm_topology(self.test_dir)
        self.assertEqual(len(errors), 1)
        self.assertIn("outsider", errors[0])
        self.assertIn("svc-db-postgres", errors[0])

    def etcd(self, count):
        self.fresh_dir()
        hosts = [f"m{i}" for i in range(5)]
        self.write(
            {
                "svc-swarm-manager": hosts,
                "svc-swarm-node": hosts,
                "svc-dcs-etcd": hosts[:count],
            }
        )
        return validate_swarm_topology(self.test_dir)

    def test_valid_etcd_member_counts(self):
        for count in (0, 1, 3, 5):
            with self.subTest(count=count):
                self.assertEqual(self.etcd(count), [])

    def test_even_etcd_member_counts_fail(self):
        for count in (2, 4):
            with self.subTest(count=count):
                errors = self.etcd(count)
                self.assertEqual(len(errors), 1)
                self.assertIn("svc-dcs-etcd", errors[0])
                self.assertIn(str(count), errors[0])

    def test_engine_group_ignored_without_swarm(self):
        self.write({"svc-db-postgres": ["h1", "h2"]})
        self.assertEqual(validate_swarm_topology(self.test_dir), [])

    def kubernetes(self, groups):
        self.fresh_dir()
        self.write(groups)
        return validate_kubernetes_topology(self.test_dir)

    def test_kubernetes_accepts_a_reference_or_an_existing_cluster(self):
        for groups in (
            {"svc-k3s-member": ["n1"], "svc-k3s-server": ["n1"]},
            {"svc-k3s-member": ["a", "b", "c", "d"], "svc-k3s-server": ["a", "b", "c"]},
            {"svc-k8s-api": ["localhost"]},
            {"svc-swarm-node": ["n1", "n2"]},
        ):
            with self.subTest(groups=groups):
                self.assertEqual(self.kubernetes(groups), [])

    def test_kubernetes_refuses_a_second_mode_in_one_inventory(self):
        errors = self.kubernetes({"svc-k8s-api": ["a"], "svc-swarm-node": ["a", "b"]})
        self.assertEqual(len(errors), 1)
        self.assertIn("exactly one deployment mode", errors[0])

    def test_kubernetes_refuses_a_role_that_is_not_enabled(self):
        roles = Path(self.test_dir) / "roles"
        for name, modes in {
            "web-app-on": {"kubernetes": {"enabled": True}},
            "web-app-off": {"kubernetes": {"enabled": False}},
            "web-app-external": {"swarm": {"enabled": True}},
        }.items():
            (roles / name / "meta").mkdir(parents=True)
            (roles / name / "templates").mkdir()
            (roles / name / ROLE_FILE_TEMPL_COMPOSE).write_text("")
            dump_yaml(
                str(roles / name / ROLE_FILE_META_SERVICES),
                {name.removeprefix("web-app-"): {"modes": modes}},
            )
        deployed = {
            name: ["a"] for name in ("web-app-on", "web-app-off", "web-app-external")
        }
        self.write({**deployed, "svc-k8s-api": ["a"], "svc-unknown": ["a"]})
        errors = validate_kubernetes_roles(self.test_dir, roles)
        self.assertEqual(len(errors), 2, errors)
        self.assertIn("web-app-external", errors[0])
        self.assertIn("web-app-off", errors[1])

        self.fresh_dir()
        self.write(deployed)
        self.assertEqual(validate_kubernetes_roles(self.test_dir, roles), [])

    def test_kubernetes_refuses_a_host_role_that_switches_it_off(self):
        roles = Path(self.test_dir) / "roles"
        for name, modes in {
            "svc-opt-cron": {"host": {"enabled": True}},
            "svc-opt-copy": {
                "host": {"enabled": True},
                "kubernetes": {"enabled": False},
            },
        }.items():
            (roles / name / "meta").mkdir(parents=True)
            dump_yaml(
                str(roles / name / ROLE_FILE_META_SERVICES),
                {name.removeprefix("svc-opt-"): {"modes": modes}},
            )
        self.write(
            {name: ["a"] for name in ("svc-opt-cron", "svc-opt-copy", "svc-k8s-api")}
        )
        errors = validate_kubernetes_roles(self.test_dir, roles)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("svc-opt-copy", errors[0])

    def test_a_customers_cluster_gets_no_role_that_needs_the_own_one(self):
        roles = Path(self.test_dir) / "roles"
        for name, more in {
            "svc-db-own": {"own_cluster": True},
            "svc-db-any": {},
        }.items():
            (roles / name / "meta").mkdir(parents=True)
            modes = {"kubernetes": {"enabled": True, **more}}
            dump_yaml(
                str(roles / name / ROLE_FILE_META_SERVICES),
                {name.removeprefix("svc-db-"): {"modes": modes}},
            )
        engines = {"svc-db-own": ["a"], "svc-db-any": ["a"]}
        self.write({**engines, "svc-k8s-api": ["a"]})
        (error,) = validate_kubernetes_roles(self.test_dir, roles)
        self.assertIn("'svc-db-own'", error)

        self.fresh_dir()
        self.write({**engines, "svc-k3s-member": ["a"], "svc-k3s-server": ["a"]})
        self.assertEqual(validate_kubernetes_roles(self.test_dir, roles), [])

    def test_kubernetes_refuses_broken_groups(self):
        for expected, groups in {
            "is empty": {"svc-k3s-member": ["a"]},
            "has 2 hosts; it must hold 1 host": {
                "svc-k3s-member": ["a", "b"],
                "svc-k3s-server": ["a", "b"],
            },
            "has 2 hosts; it must hold 1": {"svc-k8s-api": ["a", "b"]},
            "names an existing cluster": {
                "svc-k8s-api": ["a"],
                "svc-k3s-member": ["a"],
                "svc-k3s-server": ["a"],
            },
            "which is not in 'svc-k3s-member'": {
                "svc-k3s-member": ["a"],
                "svc-k3s-server": ["b"],
            },
            "both need the UDP ports": {
                "svc-k3s-member": ["a"],
                "svc-k3s-server": ["a"],
                "svc-net-wireguard": ["a", "elsewhere"],
            },
        }.items():
            with self.subTest(expected=expected):
                errors = self.kubernetes(groups)
                self.assertEqual(len(errors), 1, errors)
                self.assertIn(expected, errors[0])


if __name__ == "__main__":
    unittest.main()
