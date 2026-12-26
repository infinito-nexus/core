from __future__ import annotations

import ast
import importlib.util
import io
import logging
import sys
from contextlib import contextmanager
from types import ModuleType, SimpleNamespace
from typing import ClassVar
from unittest.mock import patch

from utils.cache.files import PROJECT_ROOT, read_text

ADDON = PROJECT_ROOT / "roles/web-app-odoo/files/addons/signin_log"
FORMAT = "%(asctime)s 7 %(levelname)s %(dbname)s %(name)s: %(message)s"
KNOWN_USER_ID = 7


class AccessDeniedError(Exception):
    pass


class MissingError(Exception):
    pass


class UnauthorizedError(Exception):
    pass


class Users:
    """
    Args:
        asked: logins the check of a password was asked for.
        refusal: exception every check raises, None accepts the sign-in.
        passkeys: account that owns each known passkey, by the answer of its device.
    """

    passkeys: ClassVar[dict[str, str]] = {"known": "alice"}
    asked: tuple = ()
    refusal: type[Exception] | None = AccessDeniedError
    login = "alice"

    def sudo(self):
        return self

    def browse(self, uid):
        self.found = uid == KNOWN_USER_ID
        return self

    def exists(self):
        return self if self.found else ()

    def _check_uid_passwd(self, uid, passwd, later=None):
        self._answer()
        return later

    def authenticate(self, credential, user_agent_env, later=None):
        if credential["type"] == "webauthn":
            if credential["webauthn_response"] not in self.passkeys:
                raise AccessDeniedError
            credential["login"] = self.passkeys[credential["webauthn_response"]]
        self.asked += (credential["login"],)
        self._answer()
        return later or {"uid": KNOWN_USER_ID}

    def _answer(self):
        if self.refusal:
            raise self.refusal


class Http:
    refusal: type[Exception] | None = UnauthorizedError

    @classmethod
    def _auth_method_bearer(cls, later=None):
        """
        Args:
            later: a parameter Odoo 19 does not have.
        """
        if cls.refusal:
            raise cls.refusal
        return later


class Application:
    """
    Args:
        serve: callable that answers the request.
    """

    def __init__(self, serve):
        self.serve = serve

    def __call__(self, environ, start_response, later=None):
        return later or self.serve()


def _module(name: str, **members: object) -> ModuleType:
    module = ModuleType(name)
    module.__dict__.update(members)
    return module


def _check_super(passwd, later=None):
    if passwd != "right":
        raise AccessDeniedError
    return later or True


def _odoo() -> SimpleNamespace:
    """
    Returns:
        fresh stand-ins of the Odoo classes the addon wraps, as ``users``,
        ``http``, ``application``, ``request`` and ``db``.
    """
    return SimpleNamespace(
        users=type("ResUsers", (Users,), dict(Users.__dict__)),
        http=type("IrHttp", (Http,), dict(Http.__dict__)),
        application=type("Application", (Application,), dict(Application.__dict__)),
        request=SimpleNamespace(httprequest=SimpleNamespace(headers={})),
        db=_module("odoo.service.db", check_super=_check_super),
    )


def _modules(odoo: SimpleNamespace) -> dict[str, ModuleType]:
    """
    Args:
        odoo: the namespace of ``_odoo``.

    Returns:
        the modules the addon imports, by name.
    """
    http = _module("odoo.http", Application=odoo.application, request=odoo.request)
    members = {
        "werkzeug": {},
        "werkzeug.exceptions": {"Unauthorized": UnauthorizedError},
        "odoo": {"http": http},
        "odoo.addons": {},
        "odoo.addons.base": {},
        "odoo.addons.base.models": {},
        "odoo.addons.base.models.ir_http": {"IrHttp": odoo.http},
        "odoo.addons.base.models.res_users": {"ResUsers": odoo.users},
        "odoo.exceptions": {
            "AccessDenied": AccessDeniedError,
            "MissingError": MissingError,
        },
        "odoo.service": {"db": odoo.db},
    }
    modules = {name: _module(name, **values) for name, values in members.items()}
    return modules | {"odoo.http": http, "odoo.service.db": odoo.db}


def _run_post_load():
    spec = importlib.util.spec_from_file_location(
        "signin_log_addon",
        ADDON / "__init__.py",
        submodule_search_locations=[str(ADDON)],
    )
    addon = importlib.util.module_from_spec(spec)
    sys.modules["signin_log_addon"] = addon
    spec.loader.exec_module(addon)
    manifest = ast.literal_eval(read_text(str(ADDON / "__manifest__.py")))
    getattr(addon, manifest["post_load"])()


@contextmanager
def loaded(environment: dict[str, str]):
    """
    Args:
        environment: the container environment.

    Yields:
        the namespace of ``_odoo`` with the addon loaded, and its ``logger``
        and ``output``.
    """
    odoo = _odoo()
    odoo.output = io.StringIO()
    odoo.logger = logging.getLogger("signin_log_addon.hooks")
    handler = logging.StreamHandler(odoo.output)
    handler.setFormatter(logging.Formatter(FORMAT, defaults={"dbname": "odoo"}))
    root = logging.getLogger()
    with (
        patch.dict(sys.modules, _modules(odoo)),
        patch.dict("os.environ", environment),
        patch.object(root, "handlers", [handler]),
        patch.object(root, "level", logging.INFO),
    ):
        odoo.logger.setLevel(logging.INFO)
        _run_post_load()
        yield odoo


def serve(odoo: SimpleNamespace, address: str, action):
    """
    Args:
        odoo: the namespace of ``loaded``.
        address: REMOTE_ADDR of the request.
        action: callable without arguments; its exception is swallowed as the
            web server would.

    Returns:
        the exception ``action`` raised, or None.
    """

    def answer():
        try:
            action()
        except Exception as error:
            return error
        return None

    return odoo.application(answer)({"REMOTE_ADDR": address}, None)
