from __future__ import annotations

import re
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from tests.utils.templating import bind_any

from . import PROJECT_ROOT

TEMPLATE = "roles/sys-svc-webserver-core/templates/default_server.conf.j2"


def render() -> str:
    def lookup(kind: str, *terms: str) -> object:
        if kind == "tls" and terms[1] == "mode":
            return "self_signed"
        raise AssertionError(f"unexpected lookup {kind!r} {terms!r}")

    def query(kind: str, *terms: object, **options: object) -> list[str]:
        if kind != "bind_any":
            raise AssertionError(f"unexpected query {kind!r} {terms!r}")
        return bind_any(False)(*terms, **options)

    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    return env.get_template(TEMPLATE).render(
        lookup=lookup,
        query=query,
        DOMAIN_PRIMARY="example.org",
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


if __name__ == "__main__":
    unittest.main()
