# covers: utils/networks/kubernetes.py
from __future__ import annotations

import unittest
import unittest.mock as mock

from utils.cache.yaml import load_yaml_str
from utils.networks.kubernetes import (
    DOMAIN,
    PROVIDER,
    cluster_domain,
    kubernetes_compose_networks,
    kubernetes_container_networks,
)


class TestClusterDomain(unittest.TestCase):
    def test_only_a_cluster_has_a_domain(self) -> None:
        for mode, expected in (
            ("kubernetes", "k8s.example"),
            ("swarm", ""),
            ("compose", ""),
        ):
            with self.subTest(mode):
                self.assertEqual(
                    expected, cluster_domain(None, {DOMAIN: "k8s.example"}, mode)
                )

    def test_a_templated_domain_is_resolved(self) -> None:
        templar = mock.Mock()
        templar.template.return_value = "k8s.example"
        self.assertEqual(
            "k8s.example",
            cluster_domain(templar, {DOMAIN: "{{ OTHER }}"}, "kubernetes"),
        )

    def test_a_missing_domain_stays_empty(self) -> None:
        self.assertEqual("", cluster_domain(None, {}, "kubernetes"))


class TestNetworks(unittest.TestCase):
    def test_a_network_kubernetes_does_not_know_is_refused(self) -> None:
        for render in (
            lambda: kubernetes_compose_networks("web-app-x", (), (), ("back",)),
            lambda: kubernetes_container_networks((), ("back",)),
        ):
            with self.subTest(render), self.assertRaisesRegex(ValueError, "'back'"):
                render()

    def test_a_joined_role_is_marked_as_the_provider(self) -> None:
        rendered = kubernetes_compose_networks("web-app-x", ("svc-db-b",), ())
        self.assertEqual(
            {"default": {}, "svc-db-b": {PROVIDER: True}},
            load_yaml_str(rendered)["networks"],
        )


if __name__ == "__main__":
    unittest.main()
