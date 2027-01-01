# covers: roles/web-app-zammad/meta/services.yml roles/web-app-zammad/meta/networks.yml roles/web-app-zammad/templates/compose.yml.j2 roles/web-app-zammad/templates/env/** roles/web-app-zammad/vars/main.yml utils/kubernetes/** tests/integration/infrastructure/kubernetes/_render.py tests/integration/infrastructure/kubernetes/_translate.py
from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes._render import templated
from tests.integration.infrastructure.kubernetes._translate import translate
from utils.cache.yaml import load_yaml_all_str
from utils.kubernetes.compose import parse_env_file
from utils.modes import COMPOSE, KUBERNETES, SWARM

ROLE = "web-app-zammad"
ENV = "templates/env/nginx.j2"
CONSUMERS = {"web-app-hermes", "web-app-openclaw", "web-app-openwebui"}
FRONTS = {"opens-nginx", "opens-zammadmcp"}
HOSTS = {
    "ZAMMAD_RAILSSERVER_HOST": "railsserver",
    "ZAMMAD_WEBSOCKET_HOST": "websocket",
}


def _callers(policy: dict) -> set[str]:
    """
    Args:
        policy: a network policy.

    Returns:
        The namespaces its ingress rules name.
    """
    return {
        name
        for rule in policy["spec"].get("ingress", ())
        for source in rule.get("from", ())
        for term in source.get("namespaceSelector", {}).get("matchExpressions", ())
        for name in term["values"]
    }


class TestTheNetworkOfThePods(unittest.TestCase):
    def test_a_consumer_reaches_the_front_and_the_adapter_alone(self) -> None:
        for variant in range(3):
            with self.subTest(variant=variant):
                _, text, refused = translate((ROLE, variant))
                self.assertEqual("", refused)
                opened = {
                    item["metadata"]["name"]
                    for item in load_yaml_all_str(text)
                    if item["kind"] == "NetworkPolicy" and _callers(item) & CONSUMERS
                }
                self.assertEqual(FRONTS, opened)

    def test_nginx_asks_the_cluster_for_the_full_name_of_a_service(self) -> None:
        for mode, suffix in (
            (COMPOSE, ""),
            (SWARM, ""),
            (KUBERNETES, f".{ROLE}.svc.cluster.local"),
        ):
            with self.subTest(mode=mode):
                given = parse_env_file(templated(ROLE, ENV, mode), ENV)
                self.assertEqual(
                    {name: f"{service}{suffix}" for name, service in HOSTS.items()},
                    {name: given[name] for name in HOSTS},
                )


if __name__ == "__main__":
    unittest.main()
