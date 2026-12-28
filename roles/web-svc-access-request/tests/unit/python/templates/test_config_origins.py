from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

VARS = PROJECT_ROOT / "roles/web-svc-access-request" / ROLE_FILE_VARS_MAIN
CLEARNET = "https://access.example.org"
ONION = "http://access.example.onion"


def origins(network_urls: list[str]) -> list[str]:
    """
    Args:
        network_urls: the answer of lookup('network_urls', origin) on the host.

    Returns:
        ACCESS_REQUEST_ORIGINS on that host.
    """
    answers = {
        ("tls", "web-svc-access-request", "url.origin"): CLEARNET,
        ("network_urls", CLEARNET): network_urls,
    }
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    expression = load_yaml(VARS)["ACCESS_REQUEST_ORIGINS"]
    return env.compile_expression(
        expression.strip().removeprefix("{{").removesuffix("}}")
    )(
        lookup=lambda *terms: answers[terms],
        application_id="web-svc-access-request",
    )


class TestConfigOrigins(unittest.TestCase):
    def test_the_service_knows_its_address_in_every_network(self) -> None:
        for addresses in ([CLEARNET], [CLEARNET, ONION]):
            with self.subTest(addresses=addresses):
                self.assertEqual(origins(addresses), addresses)


if __name__ == "__main__":
    unittest.main()
