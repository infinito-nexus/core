# covers: roles/web-app-stalwart/templates/roundcube-oauth.inc.php.j2
"""Which OAuth settings the Roundcube include emits, per SSO state and issuer network."""

from __future__ import annotations

import re
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.networks.reachability import TOR

from . import PROJECT_ROOT

TEMPLATE = (
    PROJECT_ROOT
    / "roles"
    / "web-app-stalwart"
    / "templates"
    / "roundcube-oauth.inc.php.j2"
)
SOCKS_PROXY = "socks5h://host.docker.internal:9050"
CLEARNET = {
    "sso_enabled": True,
    "login_native": False,
    "socks_proxy": "",
    "tor_multiplier": 3,
}
ONION = {**CLEARNET, "socks_proxy": SOCKS_PROXY}
LIMITS = re.compile(
    r"'connect_timeout' => (\d+)\];\s*\$config\['oauth_timeout'\] = (\d+);"
)


def _render(
    *, sso_enabled: bool, login_native: bool, socks_proxy: str, tor_multiplier: int
) -> str:
    """
    Args:
        sso_enabled: whether the role signs people in through Keycloak.
        login_native: whether the native login method is on.
        socks_proxy: the proxy that reaches an onion issuer, empty on clearnet.
        tor_multiplier: what the ``timeout`` lookup multiplies a Tor request by.

    Returns:
        The rendered PHP include.
    """

    def lookup(name: str, base: int, *, network: str) -> int:
        return base * {("timeout", TOR): tor_multiplier}[(name, network)]

    env = Environment(
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = bool
    env.globals["lookup"] = lookup
    return env.from_string(read_text(TEMPLATE)).render(
        STALWART_SSO_ENABLED=sso_enabled,
        STALWART_LOGIN_NATIVE=login_native,
        STALWART_OIDC_SOCKS_PROXY=socks_proxy,
        STALWART_WEBMAIL_OIDC_CLIENT_ID="roundcube",
        OIDC={
            "BUTTON_TEXT": "Sign in",
            "ATTRIBUTES": {"USERNAME": "preferred_username"},
            "CLIENT": {
                "AUTHORIZE_URL": "https://auth.infinito.example/auth",
                "TOKEN_URL": "https://auth.infinito.example/token",
                "USER_INFO_URL": "https://auth.infinito.example/userinfo",
                "LOGOUT_URL": "https://auth.infinito.example/logout",
            },
        },
    )


def _limits(tor_multiplier: int) -> tuple[int, int]:
    """
    Args:
        tor_multiplier: what the ``timeout`` lookup multiplies a Tor request by.

    Returns:
        The connect and the total limit rendered for an onion issuer.
    """
    rendered = _render(**{**ONION, "tor_multiplier": tor_multiplier})
    ((connect, total),) = LIMITS.findall(rendered)
    return int(connect), int(total)


class TestRoundcubeOauthConfig(unittest.TestCase):
    def test_an_onion_issuer_routes_the_back_channel_through_tor(self):
        self.assertIn(
            f"$config['http_client'] = ['proxy' => '{SOCKS_PROXY}'", _render(**ONION)
        )

    def test_the_proxy_must_hand_the_name_to_tor_to_resolve(self):
        """socks5:// resolves locally, which is what cURL refuses to do for .onion."""
        self.assertNotIn("'proxy' => 'socks5://", _render(**ONION))

    def test_an_onion_issuer_stretches_the_connect_and_the_total_limit(self):
        connect, total = _limits(1)
        self.assertGreater(connect, 0)
        self.assertGreater(total, connect)
        self.assertEqual(_limits(3), (3 * connect, 3 * total))
        self.assertEqual(_limits(7), (7 * connect, 7 * total))

    def test_a_clearnet_issuer_keeps_the_roundcube_client_defaults(self):
        rendered = _render(**CLEARNET)
        self.assertNotIn("http_client", rendered)
        self.assertNotIn("oauth_timeout", rendered)

    def test_the_login_form_hands_over_to_keycloak_while_native_is_off(self):
        self.assertIn("$config['oauth_login_redirect'] = true;", _render(**CLEARNET))

    def test_the_native_login_method_keeps_the_login_form(self):
        self.assertIn(
            "$config['oauth_login_redirect'] = false;",
            _render(**{**CLEARNET, "login_native": True}),
        )

    def test_nothing_is_emitted_without_sso(self):
        rendered = _render(**{**ONION, "sso_enabled": False})
        self.assertNotIn("$_SERVER['HTTPS']", rendered)
        self.assertNotIn("oauth_client_id", rendered)
        self.assertNotIn("http_client", rendered)


if __name__ == "__main__":
    unittest.main()
