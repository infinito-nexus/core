# covers: roles/web-app-openbao/templates/compose.yml.j2 plugins/lookup/container_extra_hosts.py utils/roles/mapping.py
"""A dual-stack OpenBao finds the onion name of Semaphore's key set in its hosts file."""

from __future__ import annotations

import unittest

from jinja2 import (
    ChainableUndefined,
    Environment,
    FunctionLoader,
    select_autoescape,
)

from plugins.lookup.container_extra_hosts import LookupModule
from utils.cache.files import read_text
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

from . import PROJECT_ROOT

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"
HOST = f"semaphore.{'a' * 56}.onion"


def pins(workspaces: bool, dual: bool) -> list[str]:
    """
    Args:
        workspaces: whether Semaphore issues the task tokens OpenBao checks.
        dual: whether the deploy runs IPv6 next to IPv4.

    Returns:
        The hosts entries the OpenBao container gets.
    """
    peers: list[str] = []

    def lookup(name, *_terms, **options):
        if name == "container_extra_hosts":
            peers.extend(options["onion_peers"])
        return ""

    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        loader=FunctionLoader(lambda _name: ""),
        lstrip_blocks=True,
        trim_blocks=True,
        undefined=ChainableUndefined,
    )
    env.filters["bool"] = bool
    env.globals["lookup"] = lookup
    env.from_string(read_text(str(ROLE_DIR / ROLE_FILE_TEMPL_COMPOSE))).render(
        NETWORK_IPV6_ACTIVE=dual,
        OPENBAO_JWT_JWKS_URL=f"http://{HOST}/.well-known/jwks.json",
        OPENBAO_WORKSPACES_ENABLED=workspaces,
    )
    module = LookupModule()
    module._vars = {"DEPLOYMENT_MODE": "compose"}
    return module._onion_peer_pins(peers)


class TestKeySetOnionPin(unittest.TestCase):
    def test_the_key_set_host_points_at_the_proxy(self):
        self.assertEqual(pins(workspaces=True, dual=True), [f"{HOST}:host-gateway"])

    def test_no_pin_without_workspaces_or_ipv6(self):
        self.assertEqual(pins(workspaces=False, dual=True), [])
        self.assertEqual(pins(workspaces=True, dual=False), [])


if __name__ == "__main__":
    unittest.main()
