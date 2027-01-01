# covers: roles/** tests/integration/infrastructure/kubernetes/** utils/** group_vars/** plugins/**
from __future__ import annotations

import unittest

from ansible.template import trust_as_template

from utils.cache.yaml import load_yaml_all_str, load_yaml_str
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

from ._render import _templar, templated
from ._translate import translate

DIRECTORY = "svc-db-openldap"
CLIENT = "web-app-opencloud"


def address(mode: str) -> str:
    templar = _templar(CLIENT, 0, mode)
    return templar.template(trust_as_template("{{ LDAP.SERVER.DOMAIN }}"))


def reachable_namespaces() -> set[str]:
    _job, text, refused = translate((CLIENT, 0))
    if refused:
        raise AssertionError(f"pick a client the translator takes: {refused}")
    return {
        namespace
        for manifest in load_yaml_all_str(text)
        if manifest["kind"] == "NetworkPolicy"
        for rule in manifest["spec"].get("egress") or []
        for target in rule.get("to") or []
        for match in (target.get("namespaceSelector") or {}).get("matchExpressions")
        or []
        for namespace in match["values"]
    }


class TestLdapAddress(unittest.TestCase):
    def test_a_pod_asks_in_the_namespace_its_rules_open(self) -> None:
        _service, namespace, _suffix = address(KUBERNETES).split(".")
        self.assertEqual(DIRECTORY, namespace)
        self.assertIn(namespace, reachable_namespaces())

    def test_a_container_asks_a_service_of_the_shared_network(self) -> None:
        for mode in (COMPOSE, SWARM):
            with self.subTest(mode):
                model = load_yaml_str(
                    templated(DIRECTORY, str(ROLE_FILE_TEMPL_COMPOSE), mode)
                )
                self.assertIn(address(mode), model["services"])


if __name__ == "__main__":
    unittest.main()
