import contextlib
import functools
import ipaddress
import logging
import os
from collections.abc import MutableMapping
from contextvars import ContextVar

from odoo import http
from odoo.addons.base.models.ir_http import IrHttp
from odoo.addons.base.models.res_users import ResUsers
from odoo.exceptions import AccessDenied, MissingError
from odoo.service import db
from werkzeug.exceptions import Unauthorized

from .guard import LineGuard, failure

_logger = logging.getLogger(__name__)
_environ = ContextVar("signin_log_environ", default=None)


def visitor_address():
    """
    Returns:
        the visitor's address without its free-text IPv6 scope, ``invalid``
        for anything else, None outside a request.
    """
    environ = _environ.get()
    if environ is None:
        return None
    try:
        address = ipaddress.ip_address(environ["REMOTE_ADDR"])
    except (KeyError, TypeError, ValueError):
        return "invalid"
    return str(type(address)(int(address)))


def _log_only(write):
    """
    Args:
        write: a function a refused sign-in calls for its log line alone.

    Returns:
        the function, which reports where it failed instead of raising.
    """

    @functools.wraps(write)
    def guarded(*args, **kwargs):
        try:
            write(*args, **kwargs)
        except Exception as error:
            with contextlib.suppress(Exception):
                _logger.error(failure(error))

    return guarded


@_log_only
def _refused(way, account):
    _logger.info("signin result=failed way=%s account=%r", way, account)


def _first(args, kwargs, name):
    """
    Args:
        args: the positional arguments of a call.
        kwargs: its named arguments.
        name: the name Odoo gives its first parameter.

    Returns:
        the first argument of the call, or None.
    """
    return args[0] if args else kwargs.get(name)


def _with_environ(call):
    @functools.wraps(call)
    def wrapper(self, *args, **kwargs):
        token = _environ.set(_first(args, kwargs, "environ"))
        try:
            return call(self, *args, **kwargs)
        finally:
            _environ.reset(token)

    return wrapper


@_log_only
def _refused_user_id(users, uid):
    user = users.sudo().browse(uid).exists()
    _refused("rpc", user.login if user else f"#{uid}")


def _with_user_id_line(check):
    @functools.wraps(check)
    def wrapper(self, *args, **kwargs):
        try:
            return check(self, *args, **kwargs)
        except (AccessDenied, MissingError):
            _refused_user_id(self, _first(args, kwargs, "uid"))
            raise

    return wrapper


def _with_unnamed_line(authenticate):
    @functools.wraps(authenticate)
    def wrapper(self, *args, **kwargs):
        credential = _first(args, kwargs, "credential")
        if not isinstance(credential, MutableMapping):
            return authenticate(self, *args, **kwargs)
        if credential.get("type") == "webauthn":
            credential.pop("login", None)
        elif not isinstance(credential.get("login"), str):
            _refused("password", "unknown")
            raise AccessDenied
        try:
            return authenticate(self, *args, **kwargs)
        except AccessDenied:
            if "login" not in credential:
                _refused("passkey", "unknown")
            raise

    return wrapper


@_log_only
def _refused_api_key():
    header = http.request.httprequest.headers.get("Authorization", "")
    if header.lower().startswith("bearer"):
        _refused("api-key", "unknown")


def _with_api_key_line(authenticate):
    @functools.wraps(authenticate)
    def wrapper(cls, *args, **kwargs):
        try:
            return authenticate(cls, *args, **kwargs)
        except (AccessDenied, Unauthorized):
            _refused_api_key()
            raise

    return wrapper


def _with_master_password_line(check):
    @functools.wraps(check)
    def wrapper(*args, **kwargs):
        try:
            return check(*args, **kwargs)
        except AccessDenied:
            _refused("master-password", "master")
            raise

    return wrapper


def post_load():
    guard = LineGuard(
        int(os.environ["ODOO_SIGNIN_LOG_LINE_MAX_BYTES"]),
        int(os.environ["ODOO_SIGNIN_LOG_TRACEBACK_MAX_LINES"]),
        visitor_address,
    )
    for handler in logging.getLogger().handlers:
        handler.addFilter(guard)
    http.Application.__call__ = _with_environ(http.Application.__call__)
    ResUsers._check_uid_passwd = _with_user_id_line(ResUsers._check_uid_passwd)
    ResUsers.authenticate = _with_unnamed_line(ResUsers.authenticate)
    IrHttp._auth_method_bearer = classmethod(
        _with_api_key_line(IrHttp._auth_method_bearer.__func__)
    )
    db.check_super = _with_master_password_line(db.check_super)
