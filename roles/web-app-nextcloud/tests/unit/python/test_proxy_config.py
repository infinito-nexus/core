from __future__ import annotations

import re
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text

TEMPLATE = PROJECT_ROOT / "roles/web-app-nextcloud/templates/config/proxy.config.php.j2"
TOR_SOCKS_PROXY = "socks5h://host.docker.internal:9050"
ONION_PROVIDER = "auth.example.onion"
CLEARNET_PROVIDER = "auth.infinito.example"


def _settings(provider: str, *, sso: bool = True) -> dict[str, str]:
    """
    Args:
        provider: host name of the sign-in service.
        sso: whether Nextcloud signs in through it.

    Returns:
        Each top level key of the rendered PHP array and its value without blanks.
    """
    environment = Environment(
        undefined=StrictUndefined,
        trim_blocks=True,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["network_of"] = lambda host: (
        "tor" if host.endswith(".onion") else "clearnet"
    )
    rendered = environment.from_string(read_text(str(TEMPLATE))).render(
        NEXTCLOUD_SSO_ENABLED=sso,
        NEXTCLOUD_OIDC_HOST=provider,
        NEXTCLOUD_TOR_SOCKS_PROXY=TOR_SOCKS_PROXY,
        NEXTCLOUD_PROXY_EXCLUDED_HOSTS=["localhost"],
    )
    return {
        key: re.sub(r"\s", "", value)
        for key, value in re.findall(
            r"^ {4}'(\w+)' => (.*?),$(?=\n {4}'|\n\])",
            rendered,
            re.MULTILINE | re.DOTALL,
        )
    }


class TestTheProxyFile(unittest.TestCase):
    def test_an_onion_sign_in_goes_through_tor(self) -> None:
        self.assertEqual(
            {
                "proxy": f"'{TOR_SOCKS_PROXY}'",
                "proxyexclude": "['localhost',]",
                "social_login_http_client": f"['proxy'=>'{TOR_SOCKS_PROXY}',]",
            },
            _settings(ONION_PROVIDER),
        )

    def test_without_an_onion_sign_in_an_earlier_proxy_is_emptied(self) -> None:
        emptied = {
            "proxy": "''",
            "proxyexclude": "[]",
            "social_login_http_client": "['proxy'=>'',]",
        }
        self.assertEqual(emptied, _settings(CLEARNET_PROVIDER))
        self.assertEqual(emptied, _settings(ONION_PROVIDER, sso=False))


if __name__ == "__main__":
    unittest.main()
