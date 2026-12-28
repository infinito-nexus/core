# covers: roles/web-app-taiga/** roles/svc-db-postgres/meta/networks.yml roles/svc-prx-openresty/meta/networks.yml utils/networks/**
from __future__ import annotations

import shlex
import unittest
from types import SimpleNamespace
from typing import Any

from ansible.plugins.filter.core import to_bool
from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.networks.render import render_compose_networks, render_container_networks
from utils.roles.entity.name import entity_name
from utils.roles.mapping import (
    ROLE_FILE_META_NETWORKS,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

APPLICATION_ID = "web-app-taiga"
DATABASE_ID = "svc-db-postgres"
SHARED_PROVIDERS = (DATABASE_ID, "svc-prx-openresty")
MODES = ("compose", "swarm")
ROLE = PROJECT_ROOT / "roles" / APPLICATION_ID
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
}
NAMES = {
    name: value
    for name, value in load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN)).items()
    if name.endswith("_SERVICE")
} | {"TAIGA_SERVICE": entity_name(APPLICATION_ID)}
BROKERS = {
    NAMES["TAIGA_EVENTS_RABBITMQ_SERVICE"]: ("TAIGA_SERVICE", "TAIGA_EVENTS_SERVICE"),
    NAMES["TAIGA_ASYNC_RABBITMQ_SERVICE"]: ("TAIGA_SERVICE", "TAIGA_ASYNC_SERVICE"),
}
VARIABLES = NAMES | {
    "application_id": APPLICATION_ID,
    "entity_name": entity_name(APPLICATION_ID),
    "compose_repository_path": "/stub",
    "DOCKER_BIND_HOST": "127.0.0.1",
    "TAIGA_CONTAINER": "taiga",
    "TAIGA_HOSTNAME": "taiga-back",
    "TAIGA_MANAGER_CONTAINER": "taiga-manager",
    "TAIGA_OIDC_ENABLED": False,
    "TAIGA_PLUGINS_ENABLED": False,
    "TAIGA_VERSION": "latest",
}


def shared_networks() -> dict[str, dict[str, Any]]:
    """
    Returns:
        A service registry with the shared networks a Taiga beside a central
        database joins.
    """
    return {
        entity_name(role): {
            "role": role,
            "entity_name": entity_name(role),
            "overlay": load_yaml(
                str(PROJECT_ROOT / "roles" / role / ROLE_FILE_META_NETWORKS)
            )["overlay"],
        }
        for role in SHARED_PROVIDERS
    }


def rendered(deployment_mode: str) -> dict[str, Any]:
    """
    Args:
        deployment_mode: ``compose`` or ``swarm``.

    Returns:
        The composition of the role with its real networks.
    """
    database = {"enabled": True, "shared": True, "id": DATABASE_ID}
    context = {
        "application_id": APPLICATION_ID,
        "deployment_mode": deployment_mode,
        "registry": shared_networks(),
        "entity_name": entity_name,
        "lookup_config": lambda _application, _path, default: default,
        "lookup_database": lambda _application, key: database[key],
    }
    renderers = {
        "container_networks": render_container_networks,
        "compose_networks": render_compose_networks,
    }

    def lookup(name: str, *_terms: Any, **options: Any) -> Any:
        if name in renderers:
            return renderers[name](**context, **options)
        return SimpleNamespace(target="/stub") if name == "volume" else ""

    environment = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        loader=ChoiceLoader(
            [DictLoader(INCLUDES), FileSystemLoader(str(PROJECT_ROOT))]
        ),
    )
    environment.filters["bool"] = to_bool
    environment.filters["quote"] = shlex.quote
    environment.globals["lookup"] = lookup
    template = environment.from_string(read_text(str(ROLE / ROLE_FILE_TEMPL_COMPOSE)))
    return load_yaml_str(template.render(**VARIABLES))


def open_to_others(composition: dict[str, Any]) -> set[str]:
    """
    Args:
        composition: what :func:`rendered` returns.

    Returns:
        The networks of the composition that containers of other applications
        join as well.
    """
    return {"default"} | {
        name
        for name, network in composition["networks"].items()
        if (network or {}).get("external")
    }


class TestBrokerNetworks(unittest.TestCase):
    def test_a_broker_joins_no_network_that_is_open_to_others(self) -> None:
        for mode in MODES:
            composition = rendered(mode)
            services, shared = composition["services"], open_to_others(composition)
            backend = set(services[NAMES["TAIGA_SERVICE"]]["networks"])
            self.assertGreater(len(shared & backend), 1)
            for broker in BROKERS:
                with self.subTest(mode=mode, broker=broker):
                    self.assertFalse(shared & set(services[broker]["networks"]))

    def test_the_services_of_taiga_still_reach_their_broker(self) -> None:
        for mode in MODES:
            services = rendered(mode)["services"]
            for broker, clients in BROKERS.items():
                for client in clients:
                    with self.subTest(mode=mode, broker=broker, client=client):
                        self.assertTrue(
                            set(services[broker]["networks"])
                            & set(services[NAMES[client]]["networks"])
                        )


if __name__ == "__main__":
    unittest.main()
