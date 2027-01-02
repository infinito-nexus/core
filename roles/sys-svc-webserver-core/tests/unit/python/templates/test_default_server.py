from __future__ import annotations

import re
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from tests.utils.role.listeners import listen_targets

from . import PROJECT_ROOT

TEMPLATE = "roles/sys-svc-webserver-core/templates/default_server.conf.j2"


def render(*, ipv4_only: bool = False) -> str:
    """Args:
        ipv4_only: whether the kernel of the host serves no IPv6.

    Returns:
        The rendered default servers.
    """

    def lookup(kind: str, *terms: str) -> object:
        if kind == "tls" and terms[1] == "mode":
            return "self_signed"
        raise AssertionError(f"unexpected lookup {kind!r} {terms!r}")

    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["bool"] = bool
    return env.get_template(TEMPLATE).render(
        lookup=lookup,
        DOMAIN_PRIMARY="example.org",
        NETWORK_KERNEL_IPV6=not ipv4_only,
        SOFTWARE_NAME="Infinito.Nexus",
    )


def server_level(rendered: str, listen: str) -> list[str]:
    """Args:
        rendered: the rendered default servers.
        listen: the ``listen`` argument that picks the server block.

    Returns:
        The server-level directives of that server block.
    """
    for block in re.findall(
        r"^server\s*\{(.*?)^\}", rendered, re.DOTALL | re.MULTILINE
    ):
        if f"listen {listen};" not in block:
            continue
        depth = 0
        directives = []
        for line in block.splitlines():
            stripped = line.strip()
            if depth == 0 and stripped.endswith(";"):
                directives.append(stripped)
            depth += stripped.count("{") - stripped.count("}")
        return directives
    raise AssertionError(f"no server listens on {listen}")


class TestTlsDefaultServer(unittest.TestCase):
    def test_a_request_routed_to_the_tls_default_server_is_misdirected(self):
        self.assertIn("return 421;", server_level(render(), "443 ssl default_server"))

    def test_the_plain_http_default_server_still_answers_not_provided(self):
        self.assertNotIn("return 421;", server_level(render(), "80 default_server"))

    def test_a_host_without_ipv6_gets_no_ipv6_listener(self):
        for kernel_ipv6, targets in (
            (True, ["80", "[::]:80", "443", "[::]:443"]),
            (False, ["80", "443"]),
        ):
            with self.subTest(kernel_ipv6=kernel_ipv6):
                rendered = render(ipv4_only=not kernel_ipv6)
                self.assertEqual(targets, listen_targets(rendered))


if __name__ == "__main__":
    unittest.main()
