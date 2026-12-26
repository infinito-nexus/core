# covers: roles/web-app-keycloak/templates/sso_proxy/container.yml.j2 utils/cache/** utils/roles/entity/**
"""The login proxy joins the networks of the Redis its config names."""

from __future__ import annotations

import json
import unittest

from ansible.plugins.filter.core import FilterModule as CoreFilters
from jinja2 import ChainableUndefined, Environment, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.entity.name import entity_name

from . import PROJECT_ROOT

TEMPLATE = PROJECT_ROOT / "roles/web-app-keycloak/templates/sso_proxy/container.yml.j2"
SERVICE = "sso-proxy"
NETWORKS = {"redis": {}, "default": None}
INSTANCE = {
    "service": SERVICE,
    "network": "clearnet",
    "port_key": "sso",
    "config_file": "proxy.cfg",
    "alpha_config_file": "alpha.yml",
}


def _proxy(swarm: bool, dual: bool, shared: bool) -> dict:
    """Args:
        swarm: whether the deployment runs in swarm mode.
        dual: whether the platform runs IPv6 next to IPv4.
        shared: whether the role uses the shared Redis.

    Returns:
        The login proxy service of one gated role.
    """
    answers = {
        ("sso", "is_proxy_gated"): True,
        ("sso", "oauth2_allowed_groups"): [],
        ("sso", "proxy_instances"): [INSTANCE],
        ("engine", "shared"): shared,
        ("domain", None): "auth.example.test",
    }

    def lookup(name: str, *terms: object, **_options: object) -> object:
        if name == "container_networks":
            return f"\nnetworks: {json.dumps(NETWORKS)}"
        key = (name, terms[-1] if name in ("sso", "engine") else None)
        return answers.get(key, "")

    environment = Environment(
        autoescape=select_autoescape(default_for_string=False),
        lstrip_blocks=True,
        trim_blocks=True,
        undefined=ChainableUndefined,
    )
    environment.filters.update(CoreFilters().filters())
    environment.filters["entity_name"] = entity_name
    environment.filters["network_of"] = lambda _domain: "clearnet"
    environment.globals["lookup"] = lookup
    rendered = environment.from_string(read_text(str(TEMPLATE))).render(
        application_id="web-app-funkwhale",
        group_names=[],
        DEPLOYMENT_MODE="swarm" if swarm else "compose",
        DOCKER_BIND_HOST="127.0.0.1",
        DOCKER_LOG_LABEL="log",
        IS_SWARM_MODE=swarm,
        NETWORK_IPV6_ACTIVE=dual,
        TLS_MODE="letsencrypt",
    )
    return load_yaml_str(rendered)[SERVICE]


class TestLoginProxyNetworks(unittest.TestCase):
    def test_compose_on_ipv4_alone_declares_no_network(self) -> None:
        for shared in (True, False):
            with self.subTest(shared=shared):
                proxy = _proxy(swarm=False, dual=False, shared=shared)
                self.assertNotIn("networks", proxy)

    def test_dual_stack_compose_joins_the_shared_redis(self) -> None:
        proxy = _proxy(swarm=False, dual=True, shared=True)
        self.assertEqual(proxy["networks"], NETWORKS)
        self.assertNotIn("deploy", proxy)

    def test_dual_stack_compose_with_its_own_redis_stays_on_the_role_network(
        self,
    ) -> None:
        self.assertNotIn("networks", _proxy(swarm=False, dual=True, shared=False))

    def test_swarm_joins_the_networks_and_stays_on_a_manager(self) -> None:
        for dual in (True, False):
            with self.subTest(dual=dual):
                proxy = _proxy(swarm=True, dual=dual, shared=False)
                self.assertEqual(proxy["networks"], NETWORKS)
                self.assertEqual(
                    proxy["deploy"]["placement"]["constraints"],
                    ["node.role == manager"],
                )


if __name__ == "__main__":
    unittest.main()
