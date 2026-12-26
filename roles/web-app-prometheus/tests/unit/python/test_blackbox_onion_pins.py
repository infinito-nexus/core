# covers: roles/web-app-prometheus/templates/compose.yml.j2 plugins/lookup/container_extra_hosts.py utils/domains/unserved.py utils/roles/mapping.py
"""A dual-stack blackbox exporter finds the onion names it probes in its hosts file."""

from __future__ import annotations

import unittest

from ansible.plugins.filter.core import FilterModule as CoreFilters
from jinja2 import (
    ChainableUndefined,
    Environment,
    FunctionLoader,
    select_autoescape,
)

from plugins.lookup.container_extra_hosts import LookupModule
from utils.cache.files import PROJECT_ROOT, read_text
from utils.domains.default_primary import default_domain_primary
from utils.domains.unserved import served_domains
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

APPLICATION_ID = "web-app-prometheus"
DOMAIN = default_domain_primary()
ONION = "a" * 56 + ".onion"
DOMAINS = {
    "web-app-docs": [f"docs.{DOMAIN}", f"docs.{ONION}"],
    "web-app-matrix": {
        "synapse": f"matrix.{DOMAIN}",
        "synapse_onion": f"matrix.{ONION}",
    },
    "web-app-gitea": [f"git.{ONION}"],
}


def pins(dual: bool) -> list[str]:
    """
    Args:
        dual: whether the deploy runs IPv6 next to IPv4.

    Returns:
        The hosts entries the blackbox exporter gets.
    """
    peers: list[str] = []

    def lookup(name, *_terms, **options):
        if name == "domains":
            return DOMAINS
        if name == "container_extra_hosts":
            peers.extend(options.get("onion_peers", []))
        return ""

    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        loader=FunctionLoader(lambda _name: ""),
        lstrip_blocks=True,
        trim_blocks=True,
        undefined=ChainableUndefined,
    )
    env.filters.update(CoreFilters().filters())
    env.filters["served_domains"] = served_domains
    env.filters["entity_name"] = entity_name
    env.globals["lookup"] = lookup
    source = PROJECT_ROOT / "roles" / APPLICATION_ID / ROLE_FILE_TEMPL_COMPOSE
    env.from_string(read_text(str(source))).render(
        application_id=APPLICATION_ID,
        CURRENT_PLAY_APPLICATIONS={"web-app-docs": {}, "web-app-matrix": {}},
        NETWORK_IPV6_ACTIVE=dual,
        PROMETHEUS_PAGE_TITLE="",
        PROMETHEUS_MCP_ENABLED=False,
    )
    module = LookupModule()
    module._vars = {"DEPLOYMENT_MODE": "compose"}
    return module._onion_peer_pins(peers)


class TestBlackboxOnionPins(unittest.TestCase):
    def test_every_onion_name_of_the_play_points_at_the_proxy(self):
        self.assertEqual(
            pins(dual=True),
            [f"docs.{ONION}:host-gateway", f"matrix.{ONION}:host-gateway"],
        )

    def test_an_ipv4_only_deploy_gets_no_new_entry(self):
        self.assertEqual(pins(dual=False), [])


if __name__ == "__main__":
    unittest.main()
