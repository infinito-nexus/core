from __future__ import annotations

import re
import secrets
import unittest

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FunctionLoader,
    StrictUndefined,
    select_autoescape,
)

from utils.cache.files import PROJECT_ROOT, read_text

PROXY = "roles/web-app-n8n/templates/proxy.conf.j2"
LOCATION = "roles/sys-svc-proxy/templates/location/html.conf.j2"
SECRET = secrets.token_hex()
STAMP = re.compile(r"proxy_set_header X-Infinito-Sso-Proxy \"([^\"]*)\";")


def vhost(gated: bool) -> str:
    """
    Args:
        gated: whether oauth2-proxy guards the application.

    Returns:
        The rendered vhost, whose location holds only the role's own directives.
    """

    def lookup(kind: str, *terms: str) -> object:
        return {
            "sso": gated,
            "tls": False,
            "config": SECRET
            if terms[-1] == "secrets.credentials.sso_proxy_secret"
            else "",
        }[kind]

    env = Environment(
        loader=ChoiceLoader(
            [
                DictLoader(
                    {
                        PROXY: read_text(str(PROJECT_ROOT / PROXY)),
                        LOCATION: "{{ webserver_location_extra_configuration }}",
                    }
                ),
                FunctionLoader(lambda _name: ""),
            ]
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["bool"] = bool
    return env.get_template(PROXY).render(
        application_id="web-app-n8n", domain="n8n.example.test", lookup=lookup
    )


class TestProxySecret(unittest.TestCase):
    def test_the_gated_location_sends_the_secret_beside_the_identity(self) -> None:
        rendered = vhost(True)
        self.assertEqual([SECRET], STAMP.findall(rendered))
        self.assertIn("proxy_set_header Remote-Email", rendered)

    def test_without_the_gate_the_secret_stays_out_of_the_vhost(self) -> None:
        self.assertNotIn(SECRET, vhost(False))


if __name__ == "__main__":
    unittest.main()
