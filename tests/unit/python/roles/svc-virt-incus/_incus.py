from __future__ import annotations

import importlib.util
import ipaddress
import json
import re
import shlex

from ansible.plugins.filter.core import (
    combine,
    dict_to_list_of_dict_key_value_elements,
    extract,
    list_of_dict_key_value_elements_to_dict,
)
from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter import api_listener
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "svc-virt-incus"
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
SERVICES = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES), default_if_missing={})
INCUS = SERVICES["incus"]
NFTABLES = read_text(str(ROLE / "templates" / "nftables.conf.j2"))
TABLE = "infinito_svc_virt_incus"
UPLINK = "eth0"
ROUTING = "authorization.client.tls-restricted"
SCRIPTLET = "authorization.scriptlet"
PI = {
    "type": "container",
    "image": "images:debian/13",
    "limits": {"cpu": 2, "memory": "4GiB", "disk": "32GiB"},
    "ipv4": "192.168.244.10",
}

_SPEC = importlib.util.spec_from_file_location(
    "incus_workspace_filters", ROLE / "filter_plugins" / "incus_workspace.py"
)
FILTERS = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(FILTERS)
_INSTANCE_SPEC = importlib.util.spec_from_file_location(
    "incus_instance_filters", ROLE / "filter_plugins" / "incus_instances.py"
)
INSTANCE_FILTERS = importlib.util.module_from_spec(_INSTANCE_SPEC)
_INSTANCE_SPEC.loader.exec_module(INSTANCE_FILTERS)
_PROXY_SPEC = importlib.util.spec_from_file_location(
    "incus_proxy_filters", ROLE / "filter_plugins" / "incus_proxy.py"
)
PROXY_FILTERS = importlib.util.module_from_spec(_PROXY_SPEC)
_PROXY_SPEC.loader.exec_module(PROXY_FILTERS)
_WIFI_SPEC = importlib.util.spec_from_file_location(
    "incus_wifi_filters", ROLE / "filter_plugins" / "wifi.py"
)
WIFI_FILTERS = importlib.util.module_from_spec(_WIFI_SPEC)
_WIFI_SPEC.loader.exec_module(WIFI_FILTERS)
_HOTPLUG_SPEC = importlib.util.spec_from_file_location(
    "incus_hotplug_filters", ROLE / "filter_plugins" / "hotplug.py"
)
HOTPLUG_FILTERS = importlib.util.module_from_spec(_HOTPLUG_SPEC)
_HOTPLUG_SPEC.loader.exec_module(HOTPLUG_FILTERS)
_SNAPSHOT_SPEC = importlib.util.spec_from_file_location(
    "incus_snapshot_filters", ROLE / "filter_plugins" / "snapshot.py"
)
SNAPSHOT_FILTERS = importlib.util.module_from_spec(_SNAPSHOT_SPEC)
_SNAPSHOT_SPEC.loader.exec_module(SNAPSHOT_FILTERS)
LISTENER = api_listener
SOURCES_SETTING = "services.incus.api.allowed_sources"
LISTEN_SETTING = "services.incus.api.listen"


def environment() -> Environment:
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters.update(FILTERS.FilterModule().filters())
    env.filters.update(INSTANCE_FILTERS.FilterModule().filters())
    env.filters.update(PROXY_FILTERS.FilterModule().filters())
    env.filters.update(WIFI_FILTERS.FilterModule().filters())
    env.filters.update(HOTPLUG_FILTERS.FilterModule().filters())
    env.filters.update(SNAPSHOT_FILTERS.FilterModule().filters())
    env.filters.update(LISTENER.FilterModule().filters())
    env.filters["combine"] = combine
    env.filters["dict2items"] = dict_to_list_of_dict_key_value_elements
    env.filters["items2dict"] = list_of_dict_key_value_elements_to_dict
    env.filters["bool"] = lambda value: str(value).lower() in ("true", "yes", "1")
    env.filters["from_json"] = json.loads
    env.filters["extract"] = extract
    env.filters["zip"] = zip
    return env


def evaluate(expression: str, variables: dict) -> object:
    """Args:
        expression: a ``{{ }}`` value of the role.
        variables: the variables it reads.

    Returns:
        The value the expression computes.
    """
    inner = expression.strip()
    if inner.startswith("{{") and inner.endswith("}}"):
        inner = inner[2:-2]
    return environment().compile_expression(inner)(**variables)


def render(template: str, variables: dict) -> str:
    """Args:
        template: a template or a ``fail_msg`` of the role.
        variables: the variables it reads.

    Returns:
        The rendered text.
    """
    return environment().from_string(template).render(**variables)


def holds(task: dict, variables: dict) -> bool:
    """Args:
        task: an ``ansible.builtin.assert`` task of the role.
        variables: the variables its conditions read.

    Returns:
        Whether every ``that`` condition holds, with the role's filters loaded.
    """
    return all(
        bool(evaluate(str(condition), variables))
        for condition in task["ansible.builtin.assert"]["that"]
    )


def ruleset(
    template: str,
    sources: list,
    workspaces: dict | None = None,
    listen: str | None = None,
    instances: dict | None = None,
) -> str:
    """Args:
        template: the nftables template.
        sources: ``services.incus.api.allowed_sources``.
        workspaces: ``services.incus.workspaces``, the role's default when None.
        listen: ``services.incus.api.listen``, the role's default when None.
        instances: ``services.incus.instances``, none when None.

    Returns:
        The rendered ruleset, with ``UPLINK`` as the host's uplink.
    """
    return render(
        template,
        {
            "FIREWALL_TABLE": TABLE,
            "INCUS_API_SOURCES": LISTENER.api_listener_sources(
                sources, SOURCES_SETTING
            ),
            "INCUS_API_PORT": LISTENER.api_listener_port(
                listen or INCUS["api"]["listen"], LISTEN_SETTING
            ),
            "INCUS_WORKSPACES": workspaces or INCUS["workspaces"],
            "INCUS_NETWORK": INCUS["network"],
            "INCUS_INSTANCES": instances or {},
            "INCUS_INSTANCE_NETWORK": INCUS["instance_network"],
            "INCUS_INSTANCE_UPLINK": UPLINK,
            "INCUS_INSTANCE_PRIVATE_RANGES": VARS["INCUS_INSTANCE_PRIVATE_RANGES"],
        },
    )


def _sets(text: str) -> dict[str, list]:
    sets = {}
    for name, body in re.findall(r"set (\w+) \{(.*?)\n  \}", text, re.DOTALL):
        elements = re.search(r"elements = \{(.*?)\}", body, re.DOTALL)
        sets[name] = [
            ipaddress.ip_network(item.strip())
            for item in (elements.group(1).split(",") if elements else [])
        ]
    return sets


def _chain(text: str, name: str) -> list[list[str]]:
    body = re.search(rf"chain {name} \{{(.*?)\n  \}}", text, re.DOTALL)
    if not body:
        return []
    return [
        shlex.split(line.strip())
        for line in body.group(1).splitlines()
        if line.strip() and not line.strip().startswith("type ")
    ]


def _name_matches(pattern: str, name: str) -> bool:
    return name.startswith(pattern[:-1]) if pattern.endswith("*") else name == pattern


def _ports(tokens: list[str]) -> tuple[set[int], int]:
    if tokens[0] != "{":
        return {int(tokens[0])}, 1
    end = tokens.index("}")
    return {int(port.rstrip(",")) for port in tokens[1:end]}, end + 1


def _networks(tokens: list[str]) -> tuple[list, int]:
    if tokens[0] != "{":
        return [ipaddress.ip_network(tokens[0])], 1
    end = tokens.index("}")
    return [ipaddress.ip_network(net.rstrip(",")) for net in tokens[1:end]], end + 1


def _family(head: str) -> str:
    return "ipv4" if head == "ip" else "ipv6"


def _nfproto(_head: str, tokens: list, packet: dict, _sets: dict) -> tuple[bool, int]:
    return packet.get("family") == tokens[1], 2


def _dport(head: str, tokens: list, packet: dict, _sets: dict) -> tuple[bool, int]:
    ports, used = _ports(tokens[1:])
    return (
        packet.get("proto", "tcp") == head and packet.get("dport") in ports,
        used + 1,
    )


def _ct_state(_head: str, tokens: list, packet: dict, _sets: dict) -> tuple[bool, int]:
    return packet.get("state", "new") in tokens[1].split(","), 2


def _not_interface(
    head: str, tokens: list, packet: dict, _sets: dict
) -> tuple[bool, int]:
    return not _name_matches(tokens[1], packet.get(head[0] + "if", "")), 2


def _interface(head: str, tokens: list, packet: dict, _sets: dict) -> tuple[bool, int]:
    return _name_matches(tokens[0], packet.get(head[0] + "if", "")), 1


def _not_in_set(head: str, tokens: list, packet: dict, sets: dict) -> tuple[bool, int]:
    if packet.get("family") != _family(head):
        return False, 3
    source = ipaddress.ip_address(packet["saddr"])
    return not any(source in network for network in sets[tokens[2].lstrip("@")]), 3


def _address(head: str, tokens: list, packet: dict, _sets: dict) -> tuple[bool, int]:
    address = packet.get(tokens[0])
    networks, used = _networks(tokens[1:])
    holds = (
        packet.get("family") == _family(head)
        and address is not None
        and any(ipaddress.ip_address(address) in net for net in networks)
    )
    return holds, used + 1


def _clause(head: str, tokens: list, rule: list[str]):
    if head == "meta" and tokens[0] == "nfproto":
        return _nfproto
    if head in ("tcp", "udp") and tokens[0] == "dport":
        return _dport
    if head == "ct" and tokens[0] == "state":
        return _ct_state
    if head in ("iifname", "oifname"):
        return _not_interface if tokens[0] == "!=" else _interface
    if head in ("ip", "ip6") and tokens[0] == "saddr" and tokens[1] == "!=":
        return _not_in_set
    if head in ("ip", "ip6") and tokens[0] in ("saddr", "daddr"):
        return _address
    raise AssertionError(f"the simulator does not know {head} in {rule}")


def _matches(rule: list[str], packet: dict, sets: dict) -> bool:
    tokens = list(rule)
    if tokens.pop() not in ("drop", "accept"):
        raise AssertionError(f"unexpected verdict in {rule}")
    while tokens:
        head = tokens.pop(0)
        holds, used = _clause(head, tokens, rule)(head, tokens, packet, sets)
        if not holds:
            return False
        del tokens[:used]
    return True


def dropped(text: str, chain: str, **packet) -> bool:
    """Args:
        text: a rendered ruleset.
        chain: ``input`` or ``forward``.
        **packet: ``family``, ``saddr``, ``iif``, ``proto`` (``tcp`` unless
            given), ``dport`` and ``state`` (``new`` unless given) for input,
            ``iif`` and ``oif`` for forward.

    Returns:
        Whether the first rule of the chain that matches the packet drops it.
    """
    sets = _sets(text)
    for rule in _chain(text, chain):
        if _matches(rule, packet, sets):
            return rule[-1] == "drop"
    return False
