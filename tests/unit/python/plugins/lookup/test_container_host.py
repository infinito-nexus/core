# covers: ansible.cfg plugins/lookup/container_host.py utils/networks/proxy.py
"""Unit tests for the container_host lookup plugin."""

from __future__ import annotations

import importlib.util
import unittest

from ansible.errors import AnsibleError

from . import PROJECT_ROOT


def _load_lookup():
    spec = importlib.util.spec_from_file_location(
        "lookup_container_host",
        str(PROJECT_ROOT / "plugins/lookup/container_host.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod.LookupModule


class _DummyTemplar:
    def __init__(self, available_variables):
        self.available_variables = available_variables

    def template(self, value):
        return value


class TestContainerHostLookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.LookupModule = _load_lookup()

    def _run(self, mode, *terms, domain="cluster.example"):
        lookup = self.LookupModule()
        lookup._loader = None
        variables = {"DEPLOYMENT_MODE": mode, "NETWORK_KUBERNETES_DOMAIN": domain}
        lookup._templar = _DummyTemplar(variables)
        return lookup.run(list(terms), variables=variables)

    def test_compose_and_swarm_keep_the_service_key(self):
        for mode in ("compose", "swarm"):
            with self.subTest(mode=mode):
                self.assertEqual(
                    self._run(mode, "web-app-nextcloud", "talk_signaling"),
                    ["talk_signaling"],
                )

    def test_kubernetes_gives_the_full_name(self):
        self.assertEqual(
            self._run("kubernetes", "web-app-taiga", "front"),
            ["front.web-app-taiga.svc.cluster.example"],
        )

    def test_a_cluster_without_a_domain_names_the_variable(self):
        with self.assertRaisesRegex(AnsibleError, "NETWORK_KUBERNETES_DOMAIN"):
            self._run("kubernetes", "web-app-taiga", "front", domain="")

    def test_kubernetes_names_the_service_as_the_translator_does(self):
        self.assertEqual(
            self._run("kubernetes", "web-app-nextcloud", "talk_signaling"),
            ["talk-signaling.web-app-nextcloud.svc.cluster.example"],
        )

    def test_unknown_mode_is_refused(self):
        with self.assertRaises(AnsibleError):
            self._run("nomad", "web-app-taiga", "front")

    def test_missing_or_empty_terms_are_refused(self):
        for terms in ((), ("web-app-taiga",), ("web-app-taiga", " "), ("", "front")):
            with self.subTest(terms=terms), self.assertRaises(AnsibleError):
                self._run("compose", *terms)


if __name__ == "__main__":
    unittest.main()
