# covers: roles/web-app-nod/** roles/web-app-nod/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/**
"""The walls between the agent, its helpers, the host and the platform."""

from __future__ import annotations

import json
import unittest

from ansible.plugins.filter.core import to_bool
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from plugins.lookup.compose_only import LookupModule as ComposeOnlyLookup
from plugins.lookup.depends_on import LookupModule as DependsOnLookup
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.networks.render import render_compose_networks, render_container_networks
from utils.roles.entity.name import entity_name
from utils.roles.mapping import (
    ROLE_FILE_META_NETWORKS,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_TEMPL_COMPOSE,
)

APP = "web-app-nod"
ROLE = PROJECT_ROOT / "roles" / APP
SERVICES = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))
VOLUMES = load_yaml(str(ROLE / ROLE_FILE_META_VOLUMES))
SUBNET = load_yaml(str(ROLE / ROLE_FILE_META_NETWORKS))["local"]["subnet"]
DATABASE = "svc-db-postgres"
FIREWALLS = {"browser": "browser-network", "workspace": "workspace-network"}
AGENT = ("nod", *FIREWALLS, *FIREWALLS.values())
MTU = 1400

INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
}


def _registry() -> dict[str, dict]:
    return {
        "postgres": {
            "role": DATABASE,
            "entity_name": "postgres",
            "overlay": {
                "modes": ["compose"],
                "topology": "shared_net",
                "consumer": {"kind": "database"},
            },
        },
        "nod": {"role": APP, "entity_name": "nod"},
    }


def _config(_application_id, path, default):
    return SUBNET if path == "networks.local.subnet" else default


def _database(_application_id, key):
    return {"enabled": True, "shared": True, "id": DATABASE}.get(key, "")


def render(**variables) -> dict:
    """Render the compose file with the network and mode lookups live.

    Args:
        variables: further template variables.

    Returns:
        The rendered compose document.
    """
    networks = {
        "application_id": APP,
        "deployment_mode": "compose",
        "registry": _registry(),
        "entity_name": entity_name,
        "lookup_config": _config,
        "lookup_database": _database,
    }

    def lookup(name, *terms, **kwargs):
        if name == "container_networks":
            return render_container_networks(**networks, **kwargs)
        if name == "compose_networks":
            return render_compose_networks(**networks, **kwargs)
        if name == "compose_only":
            return ComposeOnlyLookup().run(
                list(terms), variables={"DEPLOYMENT_MODE": "compose"}
            )[0]
        if name == "depends_on":
            return DependsOnLookup().run(
                list(terms), variables={"DEPLOYMENT_MODE": "compose"}, **kwargs
            )[0]
        return ""

    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        loader=DictLoader(INCLUDES),
    )
    env.filters["bool"] = to_bool
    env.filters["to_json"] = json.dumps
    env.globals["lookup"] = lookup
    rendered = env.from_string(read_text(str(ROLE / ROLE_FILE_TEMPL_COMPOSE))).render(
        application_id=APP,
        compose_repository_path="/opt/compose/nod/repository",
        DOCKER_BIND_HOST="127.0.0.1",
        NETWORK_PUBLIC_DNS_RESOLVERS=["192.0.2.53"],
        NOD_BUILD_CONTEXTS={},
        NOD_DOCKERFILES=SERVICES["stack"]["checkout"]["build"]["dockerfiles"],
        NOD_FIREWALL_SCRIPT=VOLUMES["firewall"]["mounts"][0]["target"],
        NOD_GATEWAY_WAITER=VOLUMES["gateway_waiter"]["mounts"][0]["target"],
        NOD_HOME=VOLUMES["workspace_tools"]["mounts"][0]["target"],
        NOD_RUNTIME_PROXY_FILE=VOLUMES["runtime_proxy"]["mounts"][0]["target"],
        NOD_REF=SERVICES["nod"]["ref"],
        NOD_CONTAINER=SERVICES["nod"]["name"],
        NOD_RUNTIME_CONTAINER=SERVICES["runtime"]["name"],
        NOD_BROWSER_CONTAINER=SERVICES["browser"]["name"],
        NOD_BROWSER_NETWORK_CONTAINER=SERVICES["browser-network"]["name"],
        NOD_WORKSPACE_CONTAINER=SERVICES["workspace"]["name"],
        NOD_WORKSPACE_NETWORK_CONTAINER=SERVICES["workspace-network"]["name"],
        **variables,
    )
    return load_yaml_str(rendered)


class TestWalls(unittest.TestCase):
    def setUp(self) -> None:
        self.document = render()
        self.services = self.document["services"]

    def test_only_the_small_proxy_mounts_the_docker_socket(self) -> None:
        holders = [
            mount["service"]
            for volume in VOLUMES.values()
            if str(volume.get("source", "")).endswith("docker.sock")
            for mount in volume["mounts"]
        ]
        self.assertEqual(holders, ["runtime"])

    def test_no_container_can_gain_rights(self) -> None:
        for name, service in self.services.items():
            with self.subTest(service=name):
                self.assertEqual(service["cap_drop"], ["ALL"])
                self.assertEqual(service["security_opt"], ["no-new-privileges:true"])
                self.assertEqual(
                    service.get("cap_add", []),
                    ["NET_ADMIN"] if name in FIREWALLS.values() else [],
                )

    def test_every_root_file_system_but_the_workspace_is_read_only(self) -> None:
        writable = {
            name
            for name, service in self.services.items()
            if service.get("read_only") is not True
        }
        self.assertEqual(writable, {"workspace"})

    def test_every_service_starts_the_scripts_it_mounts(self) -> None:
        mounts = [
            (mount["service"], mount["target"])
            for volume in VOLUMES.values()
            if volume["type"] == "config"
            for mount in volume["mounts"]
        ]
        for name, script in mounts:
            with self.subTest(service=name, script=script):
                service = self.services[name]
                start = service.get("entrypoint", []) + service.get("command", [])
                self.assertIn(script, start)

    def test_browser_and_workspace_live_behind_their_own_firewall(self) -> None:
        for name, firewall in FIREWALLS.items():
            with self.subTest(service=name):
                guarded = self.services[name]
                self.assertEqual(guarded["network_mode"], f"service:{firewall}")
                self.assertNotIn("networks", guarded)
                self.assertEqual(
                    guarded["depends_on"][firewall]["condition"], "service_healthy"
                )

    def test_a_firewall_shares_its_network_with_no_other_service(self) -> None:
        for name, firewall in FIREWALLS.items():
            with self.subTest(service=firewall):
                own = set(self.services[firewall]["networks"])
                self.assertEqual(own, {name})
                members = {
                    other
                    for other, service in self.services.items()
                    if own & set(service.get("networks") or {})
                }
                self.assertEqual(members, {firewall})

    def test_the_small_proxy_answers_the_server_only(self) -> None:
        (network,) = self.services["runtime"]["networks"]
        self.assertIs(self.document["networks"][network]["internal"], True)
        members = {
            name
            for name, service in self.services.items()
            if network in (service.get("networks") or {})
        }
        self.assertEqual(members, {"nod", "runtime"})

    def test_the_server_reaches_the_shared_database(self) -> None:
        self.assertIn("postgres", self.services["nod"]["networks"])

    def test_the_guarded_networks_follow_the_mtu_of_the_daemon(self) -> None:
        networks = render(SYS_DOCKER_DAEMONM_MTU=MTU)["networks"]
        for name in FIREWALLS:
            with self.subTest(network=name):
                self.assertEqual(
                    networks[name]["driver_opts"],
                    {"com.docker.network.driver.mtu": str(MTU)},
                )
                self.assertNotIn("driver_opts", self.document["networks"][name])


if __name__ == "__main__":
    unittest.main()
