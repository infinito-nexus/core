"""Somebody who opens the link of an invitation, without a browser."""

from __future__ import annotations

import html
import importlib
import re
import secrets
from urllib.parse import urlsplit

import requests

_env = importlib.import_module(
    "roles.web-app-keycloak.tests.unit.python.templates.test_backchannel_tls"
)

PROCEED = re.compile(r'href="([^"]*/action-token\?[^"]*)"')
FORM = re.compile(r'<form[^>]*id="kc-[^"]*form"[^>]*action="([^"]+)"')
INPUT = re.compile(r"<input\b[^>]*>")
ATTRIBUTE = re.compile(r'\b(name|value)="([^"]*)"')
SECONDS = 30


class Invitee:
    """
    Args:
        root: where the test reaches Keycloak, whose links name its public address.
    """

    def __init__(self, root: str) -> None:
        self.root = root
        self.session = requests.Session()
        self.public = urlsplit(_env.render_env(False, False)["KC_HOSTNAME"])
        self.password = f"Aa1!{secrets.token_hex(16)}"

    def go(self, url: str, form: dict[str, str] | None = None) -> requests.Response:
        """
        Args:
            url: an address of Keycloak.
            form: the fields to send, None to read the page.
        """
        parts = urlsplit(html.unescape(url))
        cookies = "; ".join(f"{c.name}={c.value}" for c in self.session.cookies)
        return self.session.request(
            "GET" if form is None else "POST",
            f"{self.root}{parts.path}?{parts.query}",
            data=form,
            headers={
                "Cookie": cookies,
                "X-Forwarded-Proto": self.public.scheme,
                "X-Forwarded-Host": self.public.netloc,
            },
            allow_redirects=False,
            timeout=SECONDS,
        )

    def accept(self, link: str) -> str:
        """
        Args:
            link: the link in the invitation of an existing account.

        Returns:
            Where Keycloak sends the person after they accepted.
        """
        return self.go(PROCEED.search(self.go(link).text)[1]).headers["Location"]

    def register(self, link: str, name: str) -> str:
        """
        Args:
            link: the link in the invitation of an address without an account.
            name: the name of the new account.

        Returns:
            Where Keycloak sends the person after they registered.
        """
        person = {"username": name, "firstName": name, "lastName": "Example"}
        return self.fill(link, "password", person)

    def fill(self, url: str, field: str, values: dict[str, str]) -> str:
        """
        Args:
            url: a page of Keycloak with a form.
            field: its field for the password, which the form wants twice.
            values: what goes into the other fields.

        Returns:
            Where Keycloak sends the person after they sent the form.
        """
        page = self.go(url).text
        fields = [dict(ATTRIBUTE.findall(tag)) for tag in INPUT.findall(page)]
        form = {f["name"]: f.get("value", "") for f in fields if "name" in f}
        form |= {**values, field: self.password, "password-confirm": self.password}
        return self.go(FORM.search(page)[1], form).headers["Location"]
