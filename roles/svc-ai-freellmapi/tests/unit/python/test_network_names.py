# covers: roles/svc-ai-freellmapi/** plugins/lookup/container_networks.py utils/networks/** utils/roles/** tests/utils/templating.py
"""Only the gateway answers to the role's name on the shared network."""

from __future__ import annotations

import unittest

from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.networks.render import render_container_networks
from utils.roles.applications.services.registry import discover_role_services
from utils.roles.entity.name import entity_name
from utils.roles.mapping import (
    ROLE_FILE_META_NETWORKS,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_TEMPL_COMPOSE,
)

ROLE = "svc-ai-freellmapi"
GATEWAY = "freellmapi"
MOCK = "mock"
ROLE_DIR = PROJECT_ROOT / "roles" / ROLE
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
}


def _networks(mode: str) -> dict[str, dict]:
    """
    Args:
        mode: the deployment mode the template renders for.

    Returns:
        The networks each service joins, keyed by service.
    """
    registry = discover_role_services(
        ROLE,
        {
            "services": load_yaml(str(ROLE_DIR / ROLE_FILE_META_SERVICES)),
            "networks": load_yaml(str(ROLE_DIR / ROLE_FILE_META_NETWORKS)),
        },
    )

    def lookup(name: str, *_terms: object, **options: bool) -> str:
        if name != "container_networks":
            return ""
        return render_container_networks(
            application_id=ROLE,
            deployment_mode=mode,
            registry=registry,
            entity_name=entity_name,
            lookup_config=lambda _role, _path, default: default,
            lookup_database=lambda _role, _key: None,
            **options,
        )

    env = Environment(
        loader=DictLoader(INCLUDES),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = bool
    env.globals["lookup"] = lookup
    rendered = env.from_string(
        read_text(str(ROLE_DIR / ROLE_FILE_TEMPL_COMPOSE))
    ).render(
        application_id=ROLE,
        FREELLMAPI_CONTAINER=GATEWAY,
        FREELLMAPI_MOCK_CONTAINER="freellmapi-mock",
        FREELLMAPI_MOCK_ENABLED=True,
        FREELLMAPI_MOCK_SCRIPT_DOCKER="/mock.js",
        NETWORK_LOOPBACK_IPV4="127.0.0.1",
    )
    return {
        name: service["networks"]
        for name, service in load_yaml_str(rendered)["services"].items()
    }


class TestFreeLlmApiNetworkNames(unittest.TestCase):
    def test_the_test_upstream_does_not_answer_to_the_gateway_name(self) -> None:
        networks = _networks("compose")
        self.assertEqual({GATEWAY, MOCK}, set(networks))
        self.assertEqual({"aliases": [GATEWAY]}, networks[GATEWAY][GATEWAY])
        self.assertIn(GATEWAY, networks[MOCK])
        self.assertFalse(networks[MOCK][GATEWAY])


if __name__ == "__main__":
    unittest.main()
