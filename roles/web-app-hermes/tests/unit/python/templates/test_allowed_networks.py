# covers: roles/web-app-hermes/** roles/web-app-hermes/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/sys-svc-proxy/templates/vhost/basic.conf.j2 roles/sys-svc-proxy/templates/location/sso_acl.conf.j2 roles/sys-svc-proxy/templates/location/html.conf.j2
from __future__ import annotations

import ipaddress
import itertools
import re
import unittest

from ansible.errors import AnsibleFilterError
from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from plugins.filter.source_networks import source_networks
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from ._vhost import SERVER_HOOKS, render_vhost

ROLE_DIR = PROJECT_ROOT / "roles/web-app-hermes"
ONION = f"agent.{'a' * 56}.onion"
NETWORKS = ["10.100.0.0/24", "2001:db8:7::/48", "198.51.100.7/32"]
LISTED = ("10.100.0.9", "2001:db8:7::9", "198.51.100.7")
FOREIGN = ("10.100.1.9", "2001:db8:8::9", "198.51.100.8", "127.0.0.1", "172.17.0.1")
ANSWERS = {
    "/": 200,
    "/v1/models": 200,
    "/health": 200,
    "/api/relay/x": 200,
    "/oauth2/callback": 200,
    "/answered-early": 204,
    "/open-to-all": 200,
}
HOOKS = {
    SERVER_HOOKS: (
        "location /oauth2/ { proxy_pass http://gate; }\n"
        "location = /answered-early { return 204; }\n"
        "location ^~ /open-to-all { allow all; proxy_pass http://open; }\n"
    )
}


def parse(text: str) -> list[tuple[list[str], list]]:
    """Args:
        text: an nginx configuration.

    Returns:
        Its directives as ``(words, children)``, children empty without a block.
    """
    tokens = iter(re.findall(r'"[^"]*"|\'[^\']*\'|[{};]|[^\s{};"\']+', text))

    def block() -> list[tuple[list[str], list]]:
        found: list[tuple[list[str], list]] = []
        words: list[str] = []
        for token in tokens:
            if token == "}":
                return found
            if token in ("{", ";"):
                found.append((words, block() if token == "{" else []))
                words = []
            else:
                words.append(token)
        return found

    return block()


def refused(access: list[list[str]], client: ipaddress._BaseAddress) -> bool:
    """Args:
    access: the allow and deny directives of one level, in order.
    client: the source address.
    """
    for verb, operand in access:
        if operand == "all" or client in ipaddress.ip_network(operand):
            return verb == "deny"
    return False


def location_for(server: list[tuple[list[str], list]], path: str) -> list:
    """Args:
        server: the directives of the server block.
        path: the request path.

    Returns:
        The directives of the location nginx picks for the path.
    """
    prefixes = {}
    for words, children in server:
        if words[0] != "location" or words[1].startswith("@"):
            continue
        if words[1] == "=" and words[2] == path:
            return children
        if words[1] != "=" and path.startswith(words[-1]):
            prefixes[words[-1]] = children
    return prefixes[max(prefixes, key=len)]


def answer(text: str, address: str, path: str) -> int:
    """Answer a request in the phase order of nginx: the rewrite directives of
    the server, the location, its ``return``, then the nearest allow/deny.

    Args:
        text: the rendered vhost.
        address: the source address.
        path: the request path.

    Returns:
        The status, 200 for a request that reaches its upstream.
    """
    client = ipaddress.ip_address(address)
    variables: dict[str, str] = {}
    server: list[tuple[list[str], list]] = []
    for words, children in parse(text):
        if words[0] == "server":
            server = children
        elif words[0] == "geo":
            ranges = {key: value for (key, value), _ in children}
            matches = [
                network
                for network in map(ipaddress.ip_network, ranges.keys() - {"default"})
                if client in network
            ]
            nearest = max(matches, key=lambda network: network.prefixlen, default=None)
            variables[words[1]] = ranges[str(nearest) if nearest else "default"]

    for words, children in server:
        if words[0] == "return":
            return int(words[1])
        if words[0] == "if" and variables[words[1].strip("()")] not in ("", "0"):
            return int(children[0][0][1])

    location = location_for(server, path)
    for words, _ in location:
        if words[0] == "return":
            return int(words[1])
    own, inherited = (
        [words for words, _ in level if words[0] in ("allow", "deny")]
        for level in (location, server)
    )
    return 403 if refused(own or inherited, client) else 200


def declared(networks: object) -> list[str]:
    """Args:
        networks: the value under `server.allowed_networks`.

    Returns:
        HERMES_ALLOWED_NETWORKS of the role for that value.
    """
    env = NativeEnvironment(undefined=StrictUndefined)
    env.filters["source_networks"] = source_networks
    definition = load_yaml(ROLE_DIR / ROLE_FILE_VARS_MAIN)["HERMES_ALLOWED_NETWORKS"]
    return env.from_string(definition).render(
        application_id="web-app-hermes",
        lookup=lambda _kind, _app, path: {"server.allowed_networks": networks}[path],
    )


class TestAllowedNetworks(unittest.TestCase):
    def assert_answers(
        self, clients: tuple[str, ...], refuse: bool, **options: object
    ) -> None:
        """Args:
        clients: the source addresses to ask from.
        refuse: whether every path has to answer 403.
        options: further arguments of the render.
        """
        for webui, gated in itertools.product((True, False), repeat=2):
            text = render_vhost(gated, webui=webui, includes=HOOKS, **options)
            for client, (path, status) in itertools.product(clients, ANSWERS.items()):
                with self.subTest(webui=webui, gated=gated, client=client, path=path):
                    self.assertEqual(
                        403 if refuse else status, answer(text, client, path)
                    )

    def test_without_a_list_everybody_is_served(self) -> None:
        self.assert_answers(LISTED + FOREIGN, refuse=False, networks=declared([]))
        self.assert_answers(FOREIGN, refuse=False, networks=[], domain=ONION)

    def test_a_listed_network_is_served(self) -> None:
        self.assert_answers(LISTED, refuse=False, networks=declared(NETWORKS))

    def test_every_other_source_is_refused_on_every_path(self) -> None:
        self.assert_answers(FOREIGN, refuse=True, networks=declared(NETWORKS))

    def test_a_list_closes_the_onion_address_for_every_source(self) -> None:
        self.assert_answers(
            LISTED + FOREIGN, refuse=True, networks=declared(NETWORKS), domain=ONION
        )

    def test_the_check_sees_a_vhost_that_lost_its_rule(self) -> None:
        for webui in (True, False):
            text = render_vhost(
                True, webui=webui, includes=HOOKS, networks=declared(NETWORKS)
            )
            lost = text.replace("if ($hermes_source_refused) { return 403; }", "")
            self.assertNotEqual(text, lost)
            with self.subTest(webui=webui):
                self.assertEqual(200, answer(lost, FOREIGN[0], "/"))

    def test_an_access_list_instead_of_the_rule_would_leave_ways_open(self) -> None:
        text = render_vhost(True, includes=HOOKS, networks=declared(NETWORKS)).replace(
            "if ($hermes_source_refused) { return 403; }", "deny all;"
        )
        self.assertEqual(
            {"/answered-early", "/open-to-all"},
            {path for path in ANSWERS if answer(text, FOREIGN[0], path) != 403},
        )

    def test_a_malformed_entry_stops_the_deploy(self) -> None:
        for value in ("10.100.0.0/24", ["10.100.0.9/24"], ["vpn"], None):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(AnsibleFilterError, "server.allowed_networks"),
            ):
                declared(value)


if __name__ == "__main__":
    unittest.main()
