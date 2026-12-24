# covers: roles/web-app-pretix/templates/env.j2
from __future__ import annotations

import unittest

from jinja2 import ChainableUndefined, DictLoader, Environment, select_autoescape

from utils.cache.files import read_text
from utils.networks.reachability import TOR

from . import PROJECT_ROOT

TEMPLATE = PROJECT_ROOT / "roles/web-app-pretix/templates/env.j2"
INCLUDE = "roles/sys-svc-container/templates/env.j2"
SOCKS_PROXY = "socks5h://host.docker.internal:9050"


def _render_env(*, socks_proxy: str, tor_multiplier: int) -> dict[str, str]:
    """
    Args:
        socks_proxy: the rendered ``PRETIX_OIDC_SOCKS_PROXY``, empty on clearnet.
        tor_multiplier: what the ``timeout`` lookup multiplies a Tor request by.

    Returns:
        The KEY=VALUE pairs of the pretix container's env file.
    """
    answers = {
        ("cpus", "web-app-pretix", "pretix"): "1",
        ("email", "web-app-pretix"): {"enabled": False},
    }

    def lookup(*terms: object, **options: str) -> object:
        if terms[0] == "timeout":
            return terms[1] * {TOR: tor_multiplier}[options["network"]]
        return answers.get(terms, {})

    env = Environment(
        loader=DictLoader({INCLUDE: "", "env.j2": read_text(str(TEMPLATE))}),
        undefined=ChainableUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = bool
    env.filters["dotenv_quote"] = str
    env.globals["lookup"] = lookup
    rendered = env.get_template("env.j2").render(
        application_id="web-app-pretix",
        NETWORK_LOOPBACK_HOSTS=[],
        POSTGRES_ALLOWED_AVG_CONNECTIONS=10,
        PRETIX_OIDC_ENABLED=True,
        PRETIX_OIDC_SOCKS_PROXY=socks_proxy,
        PRETIX_OIDC_PROXY_EXCLUDED_HOSTS=["localhost"],
    )
    return dict(line.split("=", 1) for line in rendered.splitlines() if "=" in line)


class TestOidcRequestLimit(unittest.TestCase):
    def test_an_onion_issuer_stretches_the_limit_by_the_tor_multiplier(self):
        plain, *stretched = (
            int(_render_env(socks_proxy=SOCKS_PROXY, tor_multiplier=m)["TIMEOUT"])
            for m in (1, 3, 7)
        )
        self.assertGreater(plain, 0)
        self.assertEqual(stretched, [3 * plain, 7 * plain])

    def test_clearnet_keeps_the_library_default(self):
        rendered = _render_env(socks_proxy="", tor_multiplier=3)
        self.assertIn("PRETIX_OIDC_ISSUER", rendered)
        self.assertNotIn("TIMEOUT", rendered)


if __name__ == "__main__":
    unittest.main()
