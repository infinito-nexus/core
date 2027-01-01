# covers: roles/web-app-matrix/templates/synapse.conf.j2 roles/web-app-matrix/templates/flavor/ansible/synapse.conf.j2 roles/sys-svc-proxy/templates/headers/forwarded.conf.j2
from __future__ import annotations

import re
import unittest

from jinja2 import (
    ChainableUndefined,
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    select_autoescape,
)

from utils.cache.files import read_text

from . import PROJECT_ROOT

HEADERS = "roles/sys-svc-proxy/templates/headers/"
FORWARDED = f"{HEADERS}forwarded.conf.j2"


def location(path: str) -> str:
    """
    Args:
        path: the path the location answers.

    Returns:
        A location that passes the request on with the shared forwarded headers.
    """
    return f"location {path} {{\n{{% include '{FORWARDED}' %}}\n}}\n"


SHARED = {
    "roles/sys-svc-proxy/templates/cdn.conf.j2": "",
    "roles/sys-front-tls/templates/nginx_ssl_header.j2": "",
    "roles/sys-front-inj-all/templates/server.conf.j2": "",
    "roles/web-app-prometheus/templates/nginx/locations.conf.j2": "",
    f"{HEADERS}identity_request_strips.conf.j2": "",
    f"{HEADERS}upstream_strips.conf.j2": "",
    "roles/sys-svc-proxy/templates/location/html.conf.j2": location("/"),
    "roles/sys-svc-proxy/templates/location/upload.conf.j2": location("/media"),
    "roles/sys-svc-proxy/templates/vhost/basic.conf.j2": "server {\n"
    "{{ webserver_extra_configuration }}\n" + location("/") + "}\n",
    FORWARDED: read_text(str(PROJECT_ROOT / FORWARDED)),
}
VHOSTS = {
    "compose": "roles/web-app-matrix/templates/synapse.conf.j2",
    "ansible": "roles/web-app-matrix/templates/flavor/ansible/synapse.conf.j2",
}
TOKEN = re.compile(r"\"[^\"]*\"|[{};]|[^\s{};\"]+")
CLEAR = "more_clear_input_headers"
HEADER = "X-Forwarded-For"
VISITOR = "203.0.113.7"
FORGED = "192.0.2.66"


def vhost(flavor: str, *, ipv4_only: bool = False) -> list:
    """
    Args:
        flavor: ``compose`` or ``ansible``.
        ipv4_only: whether the kernel of the host serves no IPv6.

    Returns:
        The directives of the rendered server block, see :func:`block`.
    """
    env = Environment(
        loader=ChoiceLoader([DictLoader(SHARED), FileSystemLoader(str(PROJECT_ROOT))]),
        undefined=ChainableUndefined,
        autoescape=select_autoescape(default_for_string=False, default=False),
        extensions=["jinja2.ext.do"],
    )
    env.filters["bool"] = bool
    env.filters["on_off"] = lambda _value: "off"
    rendered = env.get_template(VHOSTS[flavor]).render(
        lookup=lambda name, *_terms, **_options: (
            "proxy_pass http://matrix;" if name == "proxy_pass" else ""
        ),
        MATRIX_CONFERENCING_ELEMENT_CALL=True,
        MATRIX_SYNAPSE_LISTEN_FLAGS="8448 ssl",
        NETWORK_KERNEL_IPV6=not ipv4_only,
    )
    (server,) = block(iter(TOKEN.findall(rendered)))
    return server[-1]


def block(tokens) -> list:
    """
    Args:
        tokens: iterator over the tokens of an nginx config.

    Returns:
        One list per directive: its words, and for a block the list of its directives last.
    """
    directives, words = [], []
    for token in tokens:
        if token == "}":
            break
        if token == "{":
            directives.append([*words, block(tokens)])
            words = []
        elif token == ";":
            directives.append(words)
            words = []
        else:
            words.append(token.strip('"'))
    return directives


def named(directives: list, name: str) -> list:
    return [words for words in directives if words[0] == name]


def logged_address(server: list, answering: list) -> str:
    """
    Args:
        server: the directives of the server block.
        answering: the directives of the location that answers.

    Returns:
        The address Synapse takes from the request nginx passes on.
    """
    clears = named(answering, CLEAR) or named(server, CLEAR)
    sent = [] if any(HEADER in words for words in clears) else [FORGED]
    *_, passed = [
        words[2] for words in named(answering, "proxy_set_header") if words[1] == HEADER
    ]
    return passed.replace(
        "$proxy_add_x_forwarded_for", ", ".join([*sent, VISITOR])
    ).split(",")[0]


class TestSynapseVisitorAddress(unittest.TestCase):
    def test_a_forged_header_never_replaces_the_address_of_the_visitor(self) -> None:
        for flavor in VHOSTS:
            server = vhost(flavor)
            locations = named(server, "location")
            self.assertTrue(locations, flavor)
            for words in locations:
                with self.subTest(flavor=flavor, location=words[1:-1]):
                    self.assertEqual(logged_address(server, words[-1]), VISITOR)

    def test_a_host_without_ipv6_gets_no_ipv6_listener(self) -> None:
        for flavor in VHOSTS:
            for kernel_ipv6, targets in (
                (True, ["8448", "[::]:8448"]),
                (False, ["8448"]),
            ):
                with self.subTest(flavor=flavor, kernel_ipv6=kernel_ipv6):
                    listens = named(vhost(flavor, ipv4_only=not kernel_ipv6), "listen")
                    self.assertEqual(targets, [words[1] for words in listens])


if __name__ == "__main__":
    unittest.main()
