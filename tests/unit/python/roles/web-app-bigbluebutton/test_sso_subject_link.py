"""Greenlight links an SSO login by the Keycloak subject, never by e-mail."""

from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text

ROLE = PROJECT_ROOT / "roles" / "web-app-bigbluebutton"
SSO_START = "{% if BBB_LOGIN_SSO | bool %}"


def sso_env(enabled: bool) -> dict[str, str]:
    """
    Args:
        enabled: value of ``BBB_LOGIN_SSO``.

    Returns:
        The ``KEY=VALUE`` pairs the SSO block of env.j2 renders.
    """
    lines = read_text(str(ROLE / "templates" / "env.j2")).splitlines()
    start = lines.index(SSO_START)
    end = lines.index("{% endif %}", start)
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["bool"] = bool
    rendered = environment.from_string("\n".join(lines[start : end + 1])).render(
        BBB_LOGIN_SSO=enabled,
        OIDC={
            "CLIENT": {
                "ID": "bigbluebutton",
                "SECRET": "",
                "ISSUER_URL": "https://auth.example.org/realms/main",
            }
        },
        application_id="web-app-bigbluebutton",
        lookup=lambda *_terms: "https://meet.example.org/",
    )
    return dict(line.split("=", 1) for line in rendered.splitlines() if "=" in line)


class GreenlightSubjectLinkTests(unittest.TestCase):
    def test_the_email_fallback_is_off(self):
        self.assertEqual(sso_env(True)["USE_EMAIL_AS_EXTERNAL_ID_FALLBACK"], "false")
        self.assertEqual(sso_env(False), {})

    def test_greenlight_keys_users_by_the_sub_claim(self):
        self.assertEqual(sso_env(True)["OPENID_CONNECT_UID_FIELD"], "sub")


if __name__ == "__main__":
    unittest.main()
