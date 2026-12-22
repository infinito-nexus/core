from __future__ import annotations

import hmac
import importlib
import json
import os
import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit

from utils.cache.files import PROJECT_ROOT

ADDON = PROJECT_ROOT / "roles/web-app-odoo/files/addons/auth_oauth_https"
BASE = "https://odoo.example"
ISSUER = "https://auth.example/realms/main"
OIDC_ENV = {
    "ODOO_OIDC_ISSUER_URL": ISSUER,
    "ODOO_OIDC_TOKEN_URL": f"{ISSUER}/protocol/openid-connect/token",
    "ODOO_OIDC_CLIENT_SECRET": "s3cret-value",
}
SESSION_ID = "a" * 42 + "b" * 42
REALM, ODOO_COM, SWITCHED_OFF = 1, 2, 3


class Row(dict):
    __getattr__ = dict.__getitem__


def provider(identifier: int, endpoint: str, enabled: bool) -> Row:
    return Row(
        id=identifier,
        enabled=enabled,
        client_id=f"client-{identifier}",
        scope="openid",
        auth_endpoint=f"https://sign-in.example/{identifier}",
        validation_endpoint=endpoint,
    )


class Providers:
    rows = (
        provider(REALM, f"{ISSUER}/protocol/openid-connect/userinfo", enabled=True),
        provider(ODOO_COM, "https://accounts.odoo.com/oauth2/tokeninfo", enabled=True),
        provider(SWITCHED_OFF, "https://other.example/userinfo", enabled=False),
    )

    def sudo(self):
        return self

    def search_read(self, domain):
        return [
            dict(row)
            for row in self.rows
            if all(row[field] == value for field, _, value in domain)
        ]

    def search(self, domain):
        return next((Row(row) for row in self.search_read(domain)), Row())


class Environment(dict):
    def __call__(self, su):
        return self


class StockController:
    def signin(self, **kw):
        return "stock", kw


def module(name: str, **members) -> ModuleType:
    created = ModuleType(name)
    vars(created).update(members)
    return created


def package(name: str, path) -> ModuleType:
    return module(name, __path__=[str(path)])


def keyed_hash(env, scope, message) -> str:
    return hmac.new(
        b"database.secret", repr((scope, message)).encode(), "sha256"
    ).hexdigest()


def load_controller(request: SimpleNamespace) -> ModuleType:
    http = module(
        "odoo.http",
        STORED_SESSION_BYTES=42,
        request=request,
        route=lambda *args, **kwargs: lambda method: method,
    )
    urls = module("werkzeug.urls", url_encode=urlencode, url_quote_plus=quote_plus)
    stubs = [
        module("werkzeug", urls=urls),
        urls,
        module("odoo", http=http),
        http,
        module("odoo.addons"),
        module("odoo.addons.auth_oauth"),
        module("odoo.addons.auth_oauth.controllers"),
        module(
            "odoo.addons.auth_oauth.controllers.main",
            OAuthController=StockController,
            OAuthLogin=object,
        ),
        module("odoo.tools"),
        module("odoo.tools.misc", hmac=keyed_hash),
        package("odoo.addons.auth_oauth_https", ADDON),
        package("odoo.addons.auth_oauth_https.controllers", ADDON / "controllers"),
    ]
    with patch.dict(sys.modules, {stub.__name__: stub for stub in stubs}):
        return importlib.import_module("odoo.addons.auth_oauth_https.controllers.main")


class TestSignIn(unittest.TestCase):
    def setUp(self):
        self.request = SimpleNamespace(
            db="odoo",
            env=Environment(
                {
                    "auth.oauth.provider": Providers(),
                    "ir.config_parameter": SimpleNamespace(get_base_url=lambda: BASE),
                }
            ),
            params={},
            session=SimpleNamespace(sid=SESSION_ID, db="odoo"),
            redirect=lambda url, code: SimpleNamespace(location=url, status=code),
        )
        self.main = load_controller(self.request)
        self.forms = []
        self.enterContext(patch.dict(os.environ, OIDC_ENV))
        self.enterContext(
            patch.object(self.main.oidc_code_flow.requests, "post", self.answer)
        )

    def answer(self, url, data, **options):
        self.forms.append(data)
        return SimpleNamespace(status_code=200, json=lambda: {"access_token": "at-1"})

    def link(self, identifier: int) -> dict:
        links = {
            row["id"]: dict(parse_qsl(urlsplit(row["auth_link"]).query))
            for row in self.main.OAuthLoginHTTPS().list_providers()
        }
        return links[identifier]

    def signin(self, **callback):
        return self.main.OAuthCodeFlow().signin(**callback)

    def assert_refused(self, **callback):
        response = self.signin(**callback)
        self.assertEqual(
            (response.location, response.status), ("/web/login?oauth_error=2", 303)
        )
        self.assertEqual(self.forms, [], "a refused callback must redeem nothing")

    def test_only_the_realm_is_asked_for_a_code(self):
        realm, odoo_com = self.link(REALM), self.link(ODOO_COM)
        self.assertEqual(realm["response_type"], "code")
        self.assertEqual(realm["code_challenge_method"], "S256")
        self.assertEqual(odoo_com["response_type"], "token")
        self.assertNotIn("code_challenge", odoo_com)
        self.assertEqual(set(json.loads(odoo_com["state"])), {"d", "p", "r"})

    def test_the_code_of_the_realm_reaches_stock_odoo_as_the_token_issued_to_odoo(self):
        link = self.link(REALM)
        response = self.signin(code="abc", state=link["state"], iss=ISSUER)
        self.assertEqual(
            response, ("stock", {"state": link["state"], "access_token": "at-1"})
        )
        (form,) = self.forms
        self.assertEqual(form["client_id"], link["client_id"])
        self.assertEqual(form["redirect_uri"], link["redirect_uri"])

    def test_a_token_issued_to_another_application_is_refused_for_the_realm(self):
        self.assert_refused(access_token="foreign", state=self.link(REALM)["state"])

    def test_no_spelling_of_the_provider_id_gets_a_token_past_the_realm(self):
        state = json.loads(self.link(REALM)["state"])
        for spelling in (str(REALM), [REALM], True, float(REALM), None):
            with self.subTest(spelling=spelling):
                self.assert_refused(
                    access_token="foreign", state=json.dumps({**state, "p": spelling})
                )

    def test_no_state_without_a_database_gets_a_token_past_the_realm(self):
        state = json.loads(self.link(REALM)["state"])
        for database in (None, "", ["odoo"]):
            with self.subTest(database=database):
                self.assert_refused(
                    access_token="foreign",
                    state=json.dumps({**state, "d": database}),
                )

    def test_the_odoo_com_sign_in_keeps_its_token(self):
        callback = {"access_token": "odoo", "state": self.link(ODOO_COM)["state"]}
        self.assertEqual(self.signin(**callback), ("stock", callback))

    def test_a_switched_off_or_unknown_provider_signs_nobody_in(self):
        for identifier in (SWITCHED_OFF, 99):
            with self.subTest(provider=identifier):
                self.assert_refused(
                    access_token="foreign",
                    state=json.dumps({"d": "odoo", "p": identifier}),
                )

    def test_the_callback_belongs_to_the_browser_that_started_the_sign_in(self):
        state = self.link(REALM)["state"]
        self.request.session.sid = "c" * 84
        self.assert_refused(code="abc", state=state)

    def test_a_session_that_only_renewed_its_id_can_finish_the_sign_in(self):
        state = self.link(REALM)["state"]
        self.request.session.sid = SESSION_ID[:42] + "c" * 42
        response = self.signin(code="abc", state=state)
        self.assertEqual(response, ("stock", {"state": state, "access_token": "at-1"}))

    def test_stock_odoo_answers_the_fragment_page_and_another_database(self):
        self.assertEqual(self.signin(), ("stock", {}))
        callback = {"code": "abc", "state": json.dumps({"d": "other", "p": REALM})}
        self.assertEqual(self.signin(**callback), ("stock", callback))

    def test_the_login_page_works_after_sso_was_switched_off(self):
        with patch.dict(os.environ):
            del os.environ["ODOO_OIDC_ISSUER_URL"]
            self.assertEqual(self.link(REALM)["response_type"], "token")


if __name__ == "__main__":
    unittest.main()
