"""Wazuh's manager and indexer listen on every family of their role network."""

from __future__ import annotations

import re
import unittest
from collections import defaultdict
from ipaddress import IPv4Address

from jinja2 import DictLoader, Environment, select_autoescape

from tests.utils.templating import as_lookup, bind_any
from utils.cache.files import PROJECT_ROOT, read_text
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = PROJECT_ROOT / "roles/web-app-wazuh"
MANAGER = "wazuh.manager"
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
}
LEGACY_KEYS = [
    "WAZUH_CLUSTER_KEY",
    "WAZUH_CLUSTER_NODES",
    "WAZUH_INDEXER_HOSTS",
    "WAZUH_INDEXER_MANAGER_PASSWORD",
    "WAZUH_MANAGER_API_PASSWORD",
    "WAZUH_MANAGER_WUI_PASSWORD",
    "WAZUH_NODE_NAME",
]


def _render(template: str, dual: bool) -> str:
    """One template of the role.

    Args:
        template: its path below the role.
        dual: whether the role network is dual-stack.
    """
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
        lstrip_blocks=True,
        loader=DictLoader(INCLUDES),
    )
    env.filters["bool"] = bool
    env.filters["dotenv_quote"] = str
    plugins = defaultdict(
        lambda: lambda *_terms, **_options: [""],
        bind_any=bind_any(dual),
    )
    env.globals["lookup"] = lambda name, *terms, **options: as_lookup(
        plugins[name](*terms, **options)
    )
    return env.from_string(read_text(str(ROLE / template))).render(
        application_id=ROLE.name,
        IS_COMPOSE_MODE=True,
        WAZUH_MANAGER_CONTAINER=MANAGER,
        WAZUH_MANAGER_IPV6=dual,
    )


def _manager(dual: bool) -> dict[str, str]:
    rendered = _render("templates/manager.env.j2", dual)
    return dict(line.split("=", 1) for line in rendered.splitlines())


def _indexer_hosts(dual: bool) -> list[str]:
    return re.findall(
        r'"-Enetwork\.host=(.*)"$', _render(ROLE_FILE_TEMPL_COMPOSE, dual), re.MULTILINE
    )


class TestTheManagerFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_leaves_the_addresses_to_the_image(self) -> None:
        self.assertEqual(LEGACY_KEYS, list(_manager(dual=False)))

    def test_a_dual_stack_network_opens_the_agent_ports_to_both_families(self) -> None:
        env = _manager(dual=True)
        self.assertEqual(
            ("::", "yes"),
            (env["WAZUH_REMOTE_BIND_ADDR"], env["WAZUH_MANAGER_DUAL_STACK"]),
        )

    def test_the_cluster_port_is_bound_by_name_to_keep_ipv4(self) -> None:
        self.assertEqual(MANAGER, _manager(dual=True)["WAZUH_CLUSTER_BIND_ADDR"])


class TestTheIndexerFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_keeps_the_ipv4_wildcard(self) -> None:
        self.assertEqual([str(IPv4Address(0))], _indexer_hosts(dual=False))

    def test_a_dual_stack_network_is_served_on_both_families(self) -> None:
        self.assertEqual(["::"], _indexer_hosts(dual=True))


if __name__ == "__main__":
    unittest.main()
