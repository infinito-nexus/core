# covers: ansible.cfg meta/distros.yml plugins/lookup/** utils/__init__.py utils/cache/__init__.py utils/cache/files.py utils/cache/gitignore.py utils/cache/yaml.py utils/distros.py utils/github/__init__.py utils/github/variant/__init__.py utils/github/variant/pools.py utils/roles/__init__.py utils/roles/categories.py utils/roles/custom.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/mapping.py utils/roles/meta_lookup.py utils/security/__init__.py utils/security/engine.py utils/yaml_bootstrap.py
"""Unit tests for the container_deploy lookup plugin.

Pins the swarm ``deploy:`` head contract:

* non-swarm mode emits empty string, so callers need no mode guard.
* ``compose_mode_force`` overrides ``DEPLOYMENT_MODE``.
* the replica count is delegated to the compose_replicas SPOT: an explicit
  ``replicas=`` wins, an empty one falls back to the topology default.
* a role whose primary entity declares a placement gains the constraint
  block; one that declares none gains nothing.
* in a cluster with sandbox nodes a sandbox role stays on them and every other
  role stays off them, unless a node holds the data of the service or may
  hold it without anybody knowing which.
* children are indented two spaces under ``deploy:`` so the caller's
  ``| indent(N)`` lands the whole block at N.
"""

from __future__ import annotations

import importlib.util
import unittest

from ansible.errors import AnsibleError

from utils.cache.yaml import load_yaml_str

from . import PROJECT_ROOT

SWARM = {
    "DEPLOYMENT_MODE": "swarm",
    "IS_COMPOSE_MODE": False,
    "IS_SWARM_MODE": True,
    "application_id": "web-app-x",
    "groups": {"web-app-x": ["mgr-01", "wrk-01", "wrk-02"]},
}


def _load_lookup():
    spec = importlib.util.spec_from_file_location(
        "lookup_container_deploy",
        str(PROJECT_ROOT / "plugins/lookup/container_deploy.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class _DummyTemplar:
    def __init__(self, available_variables=None):
        self.available_variables = available_variables or {}

    def template(self, value):
        return value


class TestContainerDeployLookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_lookup()

    def setUp(self):
        self._real_placement = self.mod.get_role_placement
        self.placement = None
        self.mod.get_role_placement = lambda _role: self.placement

    def tearDown(self):
        self.mod.get_role_placement = self._real_placement

    def _run(self, variables, **kwargs):
        lm = self.mod.LookupModule()
        lm._templar = _DummyTemplar(variables)
        lm._loader = None
        return lm.run([], variables=variables, **kwargs)[0]

    def test_compose_mode_emits_nothing(self):
        self.assertEqual(self._run({**SWARM, "DEPLOYMENT_MODE": "compose"}), "")

    def test_missing_deployment_mode_emits_nothing(self):
        self.assertEqual(self._run({"application_id": "web-app-x"}), "")

    def test_compose_mode_force_overrides_deployment_mode(self):
        vars_ = {**SWARM, "DEPLOYMENT_MODE": "compose", "compose_mode_force": "swarm"}
        self.assertEqual(self._run(vars_), "deploy:\n  replicas: 3")

    def test_topology_default_without_an_override(self):
        self.assertEqual(self._run(SWARM), "deploy:\n  replicas: 3")

    def test_empty_override_falls_back_to_the_topology_default(self):
        self.assertEqual(self._run(SWARM, replicas=""), "deploy:\n  replicas: 3")

    def test_explicit_override_wins(self):
        self.assertEqual(self._run(SWARM, replicas=1), "deploy:\n  replicas: 1")

    def test_placement_is_appended_when_the_role_declares_one(self):
        self.placement = "manager"
        self.assertEqual(
            self._run(SWARM, replicas=1),
            "deploy:\n"
            "  replicas: 1\n"
            "  placement:\n"
            "    constraints:\n"
            "      - node.role == manager",
        )

    def test_a_node_with_the_data_replaces_the_placement_of_the_role(self):
        for placement in (None, "manager"):
            self.placement = placement
            with self.subTest(placement=placement):
                self.assertEqual(
                    self._run(SWARM, replicas=1, node="id-w"),
                    "deploy:\n"
                    "  replicas: 1\n"
                    "  placement:\n"
                    "    constraints:\n"
                    "      - node.id == id-w",
                )

    def _constraints(self, *, sandboxed, local=False, **kwargs):
        """
        Args:
            sandboxed: whether the role is a consumer of the sandbox.
            local: whether the volumes stay on their node instead of NFS.
            kwargs: the arguments of the lookup.

        Returns:
            The constraints of the service in a cluster with a sandbox node.
        """
        cluster = {
            **SWARM,
            "groups": {**SWARM["groups"], "svc-virt-kata": ["wrk-02"]},
            "SANDBOX_NODE_LABEL": "kata-capable",
            "storage": {"backend": "local" if local else "nfs"},
            "applications": {"web-app-x": {"services": {"kata": sandboxed}}},
        }
        deploy = load_yaml_str(self._run(cluster, replicas=1, **kwargs))["deploy"]
        return deploy.get("placement", {}).get("constraints", [])

    def test_a_cluster_with_sandbox_nodes_keeps_other_roles_off_them(self):
        for kata in ({}, {"enabled": False}):
            with self.subTest(kata=kata):
                self.assertEqual(
                    self._constraints(sandboxed=kata),
                    ["node.labels.kata-capable != true"],
                )

    def test_a_sandbox_role_keeps_its_database_on_the_sandbox_nodes(self):
        self.assertEqual(
            self._constraints(sandboxed={"enabled": True}),
            ["node.labels.kata-capable == true"],
        )

    def test_the_placement_of_the_role_stands_beside_the_sandbox_rule(self):
        self.placement = "manager"
        self.assertEqual(
            self._constraints(sandboxed={}),
            ["node.role == manager", "node.labels.kata-capable != true"],
        )

    def test_data_on_an_unnamed_node_is_not_moved_away_from(self):
        for kata in ({}, {"enabled": True}):
            with self.subTest(kata=kata):
                self.assertEqual(self._constraints(sandboxed=kata, local=True), [])

    def test_a_service_without_data_yet_follows_the_sandbox_rule(self):
        self.assertEqual(
            self._constraints(sandboxed={}, local=True, node=""),
            ["node.labels.kata-capable != true"],
        )

    def test_a_node_with_the_data_leaves_the_sandbox_rule_out(self):
        for kata in ({}, {"enabled": True}):
            with self.subTest(kata=kata):
                self.assertEqual(
                    self._constraints(sandboxed=kata, node="id-w"),
                    ["node.id == id-w"],
                )

    def test_a_positional_term_is_rejected(self):
        lm = self.mod.LookupModule()
        lm._templar = _DummyTemplar(SWARM)
        lm._loader = None
        with self.assertRaises(AnsibleError):
            lm.run([1], variables=SWARM)

    def test_missing_application_id_is_rejected(self):
        with self.assertRaises(AnsibleError):
            self._run({"DEPLOYMENT_MODE": "swarm"})


if __name__ == "__main__":
    unittest.main()
