# covers: roles/web-app-jitsi/templates/env.j2 roles/web-app-jitsi/meta/services.yml roles/web-app-jitsi/meta/legal.yml
from __future__ import annotations

import unittest
from functools import reduce
from operator import getitem

from jinja2 import (
    ChainableUndefined,
    Environment,
    FileSystemLoader,
    select_autoescape,
)

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_LEGAL, ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles" / "web-app-jitsi"
UPSTREAM = {
    "ENABLE_P2P": "true",
    "P2P_STUN_SERVERS": "meet-jit-si-turnrelay.jitsi.net:443",
}


def _environment(peer_to_peer: bool | None = None) -> dict[str, str]:
    """
    Args:
        peer_to_peer: the switch an inventory sets, none for the shipped one.

    Returns:
        The settings of the containers over what docker-jitsi-meet falls back to.
    """
    services = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
    if peer_to_peer is not None:
        services = {
            **services,
            "jitsi": {**services["jitsi"], "peer_to_peer": peer_to_peer},
        }

    def lookup(name: str, *terms: str):
        if name != "config":
            return ""
        return reduce(getitem, terms[1].split("."), {"services": services})

    environment = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=ChainableUndefined,
        autoescape=select_autoescape(),
    )
    environment.filters["bool"] = bool
    environment.filters["dotenv_quote"] = str
    text = environment.get_template(
        "roles/web-app-jitsi/templates/env.j2",
    ).render(lookup=lookup, application_id="web-app-jitsi")
    lines = (line.partition("=") for line in text.splitlines() if "=" in line)
    return {**UPSTREAM, **{name: value for name, _, value in lines}}


def _asked(settings: dict[str, str]) -> set[str]:
    if settings["ENABLE_P2P"] == "false":
        return set()
    servers = settings["P2P_STUN_SERVERS"].split(",")
    return {server.partition(":")[0] for server in servers}


class TestForeignHosts(unittest.TestCase):
    def test_a_call_asks_only_the_hosts_the_role_declares(self) -> None:
        declaration = load_yaml_any(str(ROLE / ROLE_FILE_META_LEGAL))
        declared = {entry["host"] for entry in declaration["external_hosts"]}
        self.assertLessEqual(_asked(_environment()), declared)

    def test_an_operator_can_switch_direct_calls_on(self) -> None:
        self.assertEqual(_environment(peer_to_peer=True)["ENABLE_P2P"], "true")


if __name__ == "__main__":
    unittest.main()
