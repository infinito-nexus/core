from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sys
import unittest
from contextlib import asynccontextmanager
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from . import PROJECT_ROOT

MODULE_PATH = PROJECT_ROOT / "roles/web-app-presenton/files/python/server.py"
ADMINISTRATORS = "/roles/web-app-presenton/administrator"
USERS = "/roles/web-app-presenton/user"
SECRET = "proxy-only"
DECLARED = {"LLM": "litellm", "DISABLE_IMAGE_GENERATION": True}
ENTERED = {"LLM": "chatgpt", "CODEX_MODEL": "entered by hand"}
OVERRIDE = "AUTH_OVERRIDE_FROM_ENV"


class _Select:
    def __init__(self, _model):
        pass

    def where(self, username):
        return username


class _Insert:
    def __init__(self, _model):
        pass

    def values(self, **values):
        self.row = values
        return self

    def on_conflict_do_nothing(self):
        return self.row


class _Cors:
    pass


class _OtherMiddleware:
    pass


class _Upstream:
    """Presenton as far as the bridge touches it.

    Args:
        accounts: the stored accounts by lower-case username.
        administrator: the stored administrator's name and password hash.
    """

    def __init__(self, accounts, administrator):
        self.accounts = accounts
        self.administrator = administrator
        self.log = []
        self.raced_by = None
        self.settings = SimpleNamespace(config=ENTERED)
        self.app = SimpleNamespace(
            get=lambda *_args, **_kwargs: lambda function: function,
            router=SimpleNamespace(lifespan_context=self.lifespan),
            user_middleware=[
                SimpleNamespace(cls=_OtherMiddleware),
                SimpleNamespace(cls=_Cors),
            ],
        )

    @asynccontextmanager
    async def session(self):
        yield self

    async def scalar(self, username):
        return self.accounts.get(username)

    async def execute(self, row):
        if self.raced_by is not None:
            self.accounts[row["username"].lower()] = self.raced_by
        self.accounts.setdefault(
            row["username"].lower(), SimpleNamespace(is_superuser=False, **row)
        )

    async def get(self, _model, _identifier):
        return self.settings

    async def commit(self):
        self.log.append("commit")

    async def write_token(self, account):
        return f"token-of-{account.username}"

    @asynccontextmanager
    async def lifespan(self, _application):
        self.log.append(("upstream start", os.environ.get(OVERRIDE)))
        yield {"upstream": "state"}
        self.log.append("upstream stop")

    async def migrate(self, _session):
        self.log.append(("mirrored", self.settings.config))

    def update_env_with_user_config(self):
        self.log.append("environment")

    def modules(self):
        members = {
            "api": {},
            "api.main": {"app": self.app},
            "api.v1": {},
            "api.v1.auth": {},
            "api.v1.auth.config": {
                "SESSION_COOKIE_NAME": "presenton_session",
                "get_legacy_admin_credentials": lambda: self.administrator,
            },
            "api.v1.auth.users": {
                "PASSWORD_HELPER": SimpleNamespace(
                    generate=lambda: "random",
                    hash=lambda value: f"hash-of-{value}",
                    verify_and_update=lambda plain, hashed: (
                        hashed == f"hash-of-{plain}",
                        None,
                    ),
                ),
                "get_jwt_strategy": lambda: self,
            },
            "fastapi": {"Request": object, "Response": object},
            "fastapi.middleware": {},
            "fastapi.middleware.cors": {"CORSMiddleware": _Cors},
            "models": {},
            "models.sql": {},
            "models.sql.provider_settings": {"ProviderSettings": object},
            "models.sql.user": {"User": SimpleNamespace(username="column")},
            "services": {},
            "services.database": {"async_session_maker": self.session},
            "services.provider_settings": {
                "PROVIDER_SETTINGS_ID": 1,
                "merge_provider_settings": lambda stored, declared: {
                    **stored,
                    **declared,
                },
                "migrate_provider_settings_from_file": self.migrate,
            },
            "sqlalchemy": {
                "func": SimpleNamespace(lower=lambda _column: _AnyUsername()),
                "select": _Select,
            },
            "sqlalchemy.dialects": {},
            "sqlalchemy.dialects.postgresql": {"insert": _Insert},
            "utils.user_config": {
                "update_env_with_user_config": self.update_env_with_user_config
            },
            "uvicorn": {},
        }
        stubs = {}
        for name, attributes in members.items():
            stubs[name] = ModuleType(name)
            vars(stubs[name]).update(attributes)
        return stubs


class _AnyUsername:
    """The lower-case username column: comparing it yields the wanted value."""

    __hash__ = None

    def __eq__(self, username):
        return username


def _load(accounts, administrator=(None, None)):
    upstream = _Upstream(accounts, administrator)
    environment = {
        "PRESENTON_ADMINISTRATOR_GROUP": ADMINISTRATORS,
        "PRESENTON_PROVIDER_SETTINGS": json.dumps(DECLARED),
        "PRESENTON_SSO_PROXY_SECRET": SECRET,
    }
    with (
        patch.dict(sys.modules, upstream.modules()),
        patch.dict(os.environ, environment),
    ):
        spec = importlib.util.spec_from_file_location("presenton_server", MODULE_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module, upstream


def _account(username, *, superuser=False):
    return SimpleNamespace(username=username, is_superuser=superuser)


class TestSession(unittest.TestCase):
    def setUp(self):
        self.server, self.upstream = _load(
            {
                "root": _account("root", superuser=True),
                "alice": _account("alice"),
            }
        )

    def ask(self, headers, cookies=None):
        """Args:
            headers: request headers with lower-case names.
            cookies: the parsed cookies.

        Returns:
            the Cookie header the app receives.
        """
        request = SimpleNamespace(headers=headers, cookies=cookies or {})
        response = SimpleNamespace(headers={})
        asyncio.run(self.server.session(request, response))
        return response.headers["X-Session-Cookie"]

    def gated(self, username, groups, cookies=None):
        return self.ask(
            {
                "x-infinito-sso-proxy": SECRET,
                "x-forwarded-preferred-username": username,
                "x-forwarded-groups": groups,
                "cookie": "presenton_session=browser",
            },
            cookies,
        )

    def test_a_known_person_gets_a_session_of_their_own_account(self):
        self.assertEqual(self.gated("Alice", USERS), "presenton_session=token-of-alice")
        self.assertEqual(self.upstream.log, [])

    def test_a_first_visit_creates_an_ordinary_account(self):
        self.assertEqual(
            self.gated("bob", f"{USERS},{ADMINISTRATORS}"),
            "presenton_session=token-of-bob",
        )
        created = self.upstream.accounts["bob"]
        self.assertFalse(created.is_superuser)
        self.assertEqual(created.hashed_password, "hash-of-random")
        self.assertEqual(self.upstream.log, ["commit"])

    def test_a_first_visit_that_lost_the_race_uses_the_winners_account(self):
        self.upstream.raced_by = _account("winner")
        self.assertEqual(self.gated("bob", USERS), "presenton_session=token-of-winner")

    def test_only_an_administrator_enters_the_administrator_account(self):
        self.assertEqual(self.gated("root", USERS), "")
        self.assertEqual(self.gated("root", f"{ADMINISTRATORS}-of-another-role"), "")
        self.assertEqual(
            self.gated("root", f"{USERS},{ADMINISTRATORS}"),
            "presenton_session=token-of-root",
        )

    def test_a_gated_request_without_a_name_is_signed_out(self):
        self.assertEqual(self.gated(" ", ADMINISTRATORS), "")

    def test_only_a_plain_language_tag_is_passed_on(self):
        for locale in ("en", "pt-BR"):
            with self.subTest(locale=locale):
                self.assertEqual(
                    self.gated("alice", USERS, {"NEXT_LOCALE": locale}),
                    f"presenton_session=token-of-alice; NEXT_LOCALE={locale}",
                )
        for locale in ("en; presenton_session=stolen", "en\n", ""):
            with self.subTest(locale=locale):
                self.assertEqual(
                    self.gated("alice", USERS, {"NEXT_LOCALE": locale}),
                    "presenton_session=token-of-alice",
                )

    def test_an_identity_without_the_proxy_secret_is_ignored(self):
        for sent in (
            {},
            {"x-infinito-sso-proxy": "guess"},
            {"x-infinito-sso-proxy": "ü"},
        ):
            with self.subTest(sent=sent):
                self.assertEqual(
                    self.ask(
                        {
                            "x-forwarded-preferred-username": "root",
                            "x-forwarded-groups": ADMINISTRATORS,
                            "cookie": "presenton_session=export",
                            **sent,
                        }
                    ),
                    "presenton_session=export",
                )

    def test_a_request_without_secret_and_cookie_stays_signed_out(self):
        self.assertEqual(self.ask({}), "")


class TestLifespan(unittest.TestCase):
    def start(self, administrator):
        """Args:
            administrator: the stored administrator's name and password hash.

        Returns:
            the state upstream hands out and the log of the whole run.
        """
        server, upstream = _load({}, administrator)

        async def run():
            async with server.lifespan(object()) as state:
                upstream.log.append("serving")
                return state

        declared = {"AUTH_USERNAME": "root", "AUTH_PASSWORD": "declared"}
        with patch.dict(os.environ, declared):
            os.environ.pop(OVERRIDE, None)
            state = asyncio.run(run())
        return state, upstream.log

    def test_the_declared_settings_join_the_stored_ones_before_serving(self):
        state, log = self.start(("root", "hash-of-declared"))
        self.assertEqual(state, {"upstream": "state"})
        self.assertEqual(
            log,
            [
                ("upstream start", None),
                "commit",
                ("mirrored", {**ENTERED, **DECLARED}),
                "environment",
                "serving",
                "upstream stop",
            ],
        )

    def test_only_a_changed_administrator_is_written_again(self):
        for stored, override in (
            (("root", "hash-of-declared"), None),
            (("root", "hash-of-old"), "true"),
            (("former", "hash-of-declared"), "true"),
            ((None, None), "true"),
        ):
            with self.subTest(stored=stored):
                _, log = self.start(stored)
                self.assertEqual(log[0], ("upstream start", override))


class TestMiddleware(unittest.TestCase):
    def test_no_other_origin_is_answered(self):
        _, upstream = _load({})
        self.assertEqual(
            [entry.cls for entry in upstream.app.user_middleware], [_OtherMiddleware]
        )


if __name__ == "__main__":
    unittest.main()
