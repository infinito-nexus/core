from __future__ import annotations

import importlib.util
import unittest
from types import SimpleNamespace
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT

_TEMPLATE = "roles/web-app-magento/templates/env.j2"
_STALWART_AUTH = (
    PROJECT_ROOT
    / "roles"
    / "web-app-stalwart"
    / "filter_plugins"
    / "stalwart_submission_auth.py"
)
_MAGENTO_MECHANISMS = {"plain", "login"}

_RELAY = {
    "enabled": True,
    "host": "mail.example.test",
    "port": 25,
    "username": "no-reply@example.test",
    "password": "s3cr3t",
    "from": "no-reply@example.test",
    "auth": False,
    "auth_mechanism": "off",
    "tls": False,
}
_SUBMISSION = dict(_RELAY, port=465, auth=True, auth_mechanism="on", tls=True)
_INTERNAL_SUBMISSION = dict(
    _RELAY, host="stalwart", port=587, auth=True, auth_mechanism="plain"
)


def _stalwart_submission_mechanisms() -> set[str]:
    """
    Returns:
        The SASL mechanisms Stalwart's plaintext submission listener offers.
    """
    spec = importlib.util.spec_from_file_location(
        "stalwart_submission_auth", str(_STALWART_AUTH)
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    listed = module.SUBMISSION_TERMS["saslMechanisms"].strip("[]")
    return {item.strip() for item in listed.split(",") if item.strip()}


def _lookup(email: dict[str, Any]) -> Any:
    """
    Args:
        email: what ``lookup('email', application_id)`` resolves to.

    Returns:
        A stand-in for Ansible's ``lookup`` that serves ``email`` and inert
        values for every other lookup the template reads.
    """
    user = SimpleNamespace(
        email="admin@example.test", firstname="A", lastname="B", password="pw"
    )

    def lookup(name: str, *_args: Any) -> Any:
        if name == "email":
            return email
        if name == "users":
            return user
        if name in ("tls", "objstore"):
            return False
        return "value"

    return lookup


def _render(email: dict[str, Any]) -> dict[str, str]:
    """
    Args:
        email: what ``lookup('email', application_id)`` resolves to.

    Returns:
        The rendered env file of Magento's PHP container, variable to value.
    """
    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["bool"] = bool
    env.filters["ternary"] = lambda value, yes, no: yes if value else no
    env.filters["dotenv_quote"] = str
    rendered = env.get_template(_TEMPLATE).render(
        lookup=_lookup(email),
        application_id="web-app-magento",
        HOST_TIMEZONE="UTC",
        MAGENTO_URL="https://shop.example.test",
        MAGENTO_ADMIN_USERNAME="admin",
        MAGENTO_ADMIN_PASSWORD="pw",
        MAGENTO_DOMAIN="shop.example.test",
    )
    return dict(
        line.split("=", 1)
        for line in rendered.splitlines()
        if "=" in line and not line.startswith("#")
    )


class TestMagentoSmtpAuth(unittest.TestCase):
    def test_internal_submission_uses_a_mechanism_stalwart_offers(self) -> None:
        offered = _stalwart_submission_mechanisms()
        auth = _render(_INTERNAL_SUBMISSION)["SMTP_AUTH"]
        self.assertIn(
            auth,
            offered,
            "Symfony Mailer aborts with 'Failed to find an authenticator' when "
            "Magento's mechanism is not one the submission listener offers",
        )

    def test_internal_submission_stays_plaintext(self) -> None:
        self.assertEqual(_render(_INTERNAL_SUBMISSION)["SMTP_SSL"], "none")

    def test_tls_submission_authenticates(self) -> None:
        self.assertIn(_render(_SUBMISSION)["SMTP_AUTH"], _MAGENTO_MECHANISMS)

    def test_relay_without_auth_sends_no_credentials(self) -> None:
        self.assertEqual(_render(_RELAY)["SMTP_AUTH"], "none")


if __name__ == "__main__":
    unittest.main()
