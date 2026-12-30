from __future__ import annotations

import unittest
from urllib.parse import parse_qs, urlsplit

from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.network_of import network_of
from utils.cache.files import PROJECT_ROOT, read_text

TEMPLATE = PROJECT_ROOT / "roles/sys-front-inj-logout/templates/logout_one_liner.js.j2"
ONION = "a" * 56 + ".onion"
LOGOUT_URL = "https://auth.example/realms/example/protocol/openid-connect/logout"
LOGOUT_RETURN_URL = "https://auth.example/infinito/logout-return/"


def logout_target(domain: str, networks: list[str]) -> str:
    """
    Args:
        domain: the vhost that receives the logout link.
        networks: the networks a sibling of the logout conductor serves.
    """

    def lookup(name, *terms):
        if name == "logout_networks" and terms == ("web-svc-logout",):
            return networks
        if name == "debug" and terms == ("sys-front-inj-logout",):
            return False
        raise AssertionError(f"unexpected lookup: {name!r} {terms!r}")

    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["network_of"] = network_of
    rendered = env.from_string(read_text(str(TEMPLATE))).render(
        lookup=lookup,
        domain=domain,
        application_id="web-app-nextcloud",
        OIDC={
            "CLIENT": {
                "LOGOUT_URL": LOGOUT_URL,
                "LOGOUT_RETURN_URL": LOGOUT_RETURN_URL,
                "ID": "example",
            }
        },
    )
    return rendered.split("initLogoutPatch(")[1].split("'")[1]


class TestLogoutOneLiner(unittest.TestCase):
    def test_the_canonical_vhost_keeps_the_bare_issuer_logout(self):
        self.assertEqual(logout_target("next.cloud.example", ["tor"]), LOGOUT_URL)

    def test_the_onion_vhost_hands_the_issuer_no_onion_address(self):
        target = urlsplit(logout_target(f"next.cloud.{ONION}", ["tor"]))
        self.assertEqual(f"{target.scheme}://{target.netloc}{target.path}", LOGOUT_URL)
        self.assertEqual(
            parse_qs(target.query),
            {
                "client_id": ["example"],
                "post_logout_redirect_uri": [f"{LOGOUT_RETURN_URL}tor"],
            },
            "Keycloak writes the return address into its own clearnet page",
        )

    def test_a_network_without_a_conductor_keeps_the_bare_issuer_logout(self):
        self.assertEqual(logout_target(f"next.cloud.{ONION}", []), LOGOUT_URL)


if __name__ == "__main__":
    unittest.main()
