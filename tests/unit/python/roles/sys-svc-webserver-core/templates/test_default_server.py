from __future__ import annotations

import re
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from . import PROJECT_ROOT

TEMPLATE = "roles/sys-svc-webserver-core/templates/default_server.conf.j2"
EDGE_LISTEN = "10.208.0.1:16599"
APP_HOST_LISTEN = "0.0.0.0:16599"


def render(edge_onion: bool, app_host_onion: bool) -> str:
    """
    Args:
        edge_onion: ``ACCESS_ONION_ENABLED`` of the edge host.
        app_host_onion: ``ACCESS_ONION_ENABLED`` of the host the template renders on.
    """
    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["bool"] = bool
    return env.get_template(TEMPLATE).render(
        lookup=lambda kind, *terms: "self_signed",
        SOFTWARE_NAME="Infinito.Nexus",
        DOMAIN_PRIMARY="example.org",
        ACCESS_EDGE_HOST="edge-1",
        hostvars={
            "edge-1": {
                "ACCESS_ONION_ENABLED": edge_onion,
                "ACCESS_ONION_LISTEN": EDGE_LISTEN,
            }
        },
        ACCESS_ONION_ENABLED=app_host_onion,
        ACCESS_ONION_LISTEN=APP_HOST_LISTEN,
    )


def listens(rendered: str) -> list[str]:
    return re.findall(r"^\s*listen (\S+) default_server;$", rendered, re.MULTILINE)


class TestOnionListener(unittest.TestCase):
    def test_the_edge_opens_the_onion_listener(self):
        self.assertIn(EDGE_LISTEN, listens(render(True, False)))

    def test_an_app_host_cannot_open_the_onion_listener(self):
        self.assertNotIn(APP_HOST_LISTEN, listens(render(False, True)))
        self.assertNotIn(EDGE_LISTEN, listens(render(False, True)))


if __name__ == "__main__":
    unittest.main()
