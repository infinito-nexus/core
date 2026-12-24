"""The healthcheck script gets every value it reads."""

from __future__ import annotations

import re
import unittest

from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-stalwart"
SCRIPT = ROLE / "files" / "shell" / "healthcheck.sh"
TEMPLATE = ROLE / "templates" / "env" / "stalwart.j2"
INCLUDE = "roles/sys-svc-container/templates/env.j2"
ISSUER = "https://auth.example/realms/infinito"
DISCOVERY = f"{ISSUER}/.well-known/openid-configuration"

_READ = re.compile(r"\$\{(STALWART_\w+)\}")


def _environment(*, sso: bool) -> dict[str, str]:
    """The rendered ``templates/env/stalwart.j2``.

    Args:
        sso: whether the role signs people in through Keycloak.

    Returns:
        ``{key: value}`` of the container environment.
    """
    environment = Environment(
        loader=DictLoader({INCLUDE: "", "env": read_text(str(TEMPLATE))}),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["bool"] = bool
    environment.filters["dotenv_quote"] = str
    text = environment.get_template("env").render(
        OIDC={"CLIENT": {"ISSUER_URL": ISSUER, "DISCOVERY_DOCUMENT": DISCOVERY}},
        STALWART_ADMIN_USER="admin",
        STALWART_ADMIN_PASSWORD="x",
        STALWART_DOMAIN="mail.example",
        STALWART_LOCAL_BASE_URL="http://127.0.0.1:8080",
        STALWART_OIDC_SOCKS_PROXY="",
        STALWART_SSO_ENABLED=sso,
    )
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


class TestTheHealthcheckWiring(unittest.TestCase):
    def test_every_value_the_script_reads_is_set(self):
        read = set(_READ.findall(read_text(str(SCRIPT))))
        self.assertIn("STALWART_OIDC_ISSUER", read)
        for sso in (True, False):
            with self.subTest(sso=sso):
                self.assertEqual(read - set(_environment(sso=sso)), set())

    def test_the_script_asks_for_the_sign_in_of_the_mail_domain(self):
        values = _environment(sso=True)
        self.assertEqual(values["STALWART_LOGIN_PROBE"], "postmaster@mail.example")
        self.assertEqual(values["STALWART_OIDC_ISSUER"], ISSUER)
        self.assertEqual(values["STALWART_OIDC_DISCOVERY"], DISCOVERY)

    def test_without_sso_there_is_no_issuer_to_reconnect(self):
        self.assertEqual(_environment(sso=False)["STALWART_OIDC_ISSUER"], "")


if __name__ == "__main__":
    unittest.main()
