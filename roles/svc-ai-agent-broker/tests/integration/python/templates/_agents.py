from __future__ import annotations

import json
import re
from types import SimpleNamespace

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from tests.integration.infrastructure.kubernetes._render import (
    ROLES,
    _text,
    _variables,
    templated,
)
from tests.utils.agent_broker import declared, load_module, programs_of
from utils.cache.yaml import load_yaml_all_str, load_yaml_any
from utils.modes import KUBERNETES

ROLE = "svc-ai-agent-broker"
TASKS = ROLES / ROLE / "tasks/01_kubernetes.yml"
PORT = declared()["ports"]["internal"]["http"]
SERVERS = {"n1": "192.0.2.10", "n2": "192.0.2.11", "n3": "192.0.2.12"}
API_PORT = 6443
API = [
    {
        "endpoints": [{"addresses": [address]} for address in SERVERS.values()],
        "ports": [{"name": "https", "port": API_PORT, "protocol": "TCP"}],
    }
]


def templar(servers: dict[str, str], api: list[dict]) -> Templar:
    """
    Args:
        servers: the address of every server of the cluster, by its name.
        api: the EndpointSlices the cluster answers with for its own API.

    Returns:
        What renders a value or a template of the broker in kubernetes mode.
    """
    known = _variables(ROLE, 0)
    return Templar(
        loader=DataLoader(),
        variables={
            **known,
            "DEPLOYMENT_MODE": KUBERNETES,
            "agent_broker_api": api,
            "groups": {**known["groups"], "svc-k3s-member": list(servers)},
            "hostvars": {
                name: {
                    "networks": known["networks"],
                    "ansible_facts": {
                        **known["ansible_facts"],
                        "all_ipv4_addresses": [address],
                        "all_ipv6_addresses": [],
                    },
                }
                for name, address in servers.items()
            },
        },
    )


def applied() -> list[list[dict]]:
    """
    Returns:
        What each task that calls ``kubectl apply`` hands over, in their order.
    """
    known = templar(SERVERS, API)
    commands = [
        task["ansible.builtin.command"]
        for task in load_yaml_any(str(TASKS))
        if "ansible.builtin.command" in task
    ]
    names = [
        re.search(r"lookup\('template', '([^']+)'\)", command["stdin"]).group(1)
        for command in commands
        if "apply" in command["argv"]
    ]
    return [
        load_yaml_all_str(_text(known, ROLES / ROLE / "templates" / name))
        for name in names
    ]


def runtime_class() -> dict:
    """
    Returns:
        What the own cluster says about the sandbox runtime.
    """
    (item,) = load_yaml_all_str(
        templated("svc-k3s-member", "templates/runtime_class.yml.j2", KUBERNETES)
    )
    return item


def agents() -> dict[str, dict]:
    """
    Returns:
        The pod the broker asks the cluster for, by the platform of its agent.
    """
    known = templar(SERVERS, API)

    def value(name: str) -> dict:
        return json.loads(
            known.template(trust_as_template(f"{{{{ {name} | to_json }}}}"))
        )

    settings, platforms = value("AGENT_BROKER_PODS"), value("AGENT_BROKER_PLATFORMS")
    offered = SimpleNamespace(
        platforms={
            name: {**spec, **settings["platforms"][name]}
            for name, spec in platforms.items()
        }
    )
    pods = load_module("pods")
    pod_agents = load_module("pod_agents", agents=load_module("agents"))
    backend = pods.PodBackend(
        cluster=None,
        settings=settings,
        runtime=value("AGENT_BROKER_RUNTIME"),
        handover_url=f"http://broker:{PORT}/agent",
        secret="fixture",
    )
    with programs_of(pods):
        return {
            name: backend.manifest(
                pod_agents.PodAgents._spec(offered, name, "owner", "")
            )
            for name in offered.platforms
        }
