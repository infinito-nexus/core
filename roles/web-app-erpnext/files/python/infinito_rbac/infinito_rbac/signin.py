import base64
import contextlib
import functools
import ipaddress
import json
import os
import re
import sys
import traceback
import unicodedata

import frappe
from frappe.auth import HTTPRequest

GUEST = ("", "Guest", None)
UNKNOWN = "unknown"
MARKS_AMONG_LETTERS = re.compile(
    "[\u06de\ufc5e-\ufc63\ufcf2-\ufcf4\ufe70-\ufe7f\uff9e\uff9f]"
)
ROUTE = re.compile("/api/(?:v[12]/)?method/([^/]+)(?:/([^/]+))?")
USER_MODULE = "frappe.core.doctype.user.user"
CALLBACK_MODULES = ("frappe.integrations.oauth2_logins", "infinito_rbac.login")
CALLBACKS = tuple(f"{module}.login_via_" for module in CALLBACK_MODULES)
WAYS = {
    "frappe.core.api.user_invitation.accept_invitation": "invitation",
    f"{USER_MODULE}.impersonate": "impersonation",
    f"{USER_MODULE}.verify_password": "password-check",
    "frappe.integrations.oauth2.get_token": "oauth-token",
    "frappe.www.login.login_via_key": "email-link",
    "frappe.www.login.login_via_token": "login-token",
    **{f"{module}.custom": "sso" for module in CALLBACK_MODULES},
}


def log_only(hook):
    """
    Args:
        hook: a function a request runs for its log line alone.

    Returns:
        The function, which reports where it failed instead of raising.
    """

    @functools.wraps(hook)
    def guarded(*args, **kwargs):
        try:
            return hook(*args, **kwargs)
        except Exception as error:
            place = traceback.extract_tb(error.__traceback__)[-1]
            with contextlib.suppress(Exception):
                print(
                    f"the sign-in log failed: {type(error).__name__} "
                    f"in {place.name}, line {place.lineno}",
                    file=sys.stderr,
                )
            return None

    return guarded


def visible(text):
    """
    Args:
        text: the text of one field.

    Returns:
        The text without what the database skips when it compares names:
        control characters, marks and repeated spaces.
    """
    skipped = {
        ord(char): None
        for char in set(text)
        if unicodedata.category(char)[0] in "CM" or MARKS_AMONG_LETTERS.match(char)
    }
    return " ".join(text.translate(skipped).split())


def quoted(value, limit):
    """
    Args:
        value: the text of one field.
        limit: the most bytes the field takes, without its quotes.

    Returns:
        The text as a JSON string of ASCII characters. A longer one loses its
        invisible characters and is then cut between two others.
    """
    if len(value) > limit or len(json.dumps(value)) - 2 > limit:
        value = visible(value)
    pieces = []
    size = 0
    for char in value[:limit]:
        piece = json.dumps(char)[1:-1]
        size += len(piece)
        if size > limit:
            break
        pieces.append(piece)
    return f'"{"".join(pieces)}"'


def visitor_address():
    """
    Returns:
        The address of the request's visitor without a scope id, or "invalid".
    """
    if frappe.local.request_ip is None:
        HTTPRequest.__new__(HTTPRequest).set_request_ip()
    try:
        parsed = ipaddress.ip_address(frappe.local.request_ip)
    except ValueError:
        return "invalid"
    return str(type(parsed)(int(parsed)))


def write_line(result, way, account):
    """
    Args:
        result: ``ok`` for a new session, ``failed`` for a refused attempt.
        way: the fixed word of the way in.
        account: the account that was tried, or anything else for an unknown one.
    """
    limit = int(os.environ["ERPNEXT_SIGNIN_LOG_FIELD_MAX_BYTES"])
    name = account if isinstance(account, str) and account else UNKNOWN
    line = (
        f"signin result={result} way={way} account={quoted(name, limit)} "
        f"address={quoted(visitor_address(), limit)}\n"
    )
    os.write(int(os.environ["ERPNEXT_SIGNIN_LOG_FD"]), line.encode())


@log_only
def attempt(way, account):
    """
    Args:
        way: the fixed word of the way in this request takes.
        account: the account it tries.
    """
    frappe.flags.signin_attempt = (way, account)


@log_only
def on_auth():
    frappe.flags.signin_known = frappe.session.user not in GUEST


@log_only
def on_session_creation():
    if frappe.session.user not in GUEST:
        frappe.flags.signin_user = frappe.session.user


def key_owner(scheme, credential):
    """
    Args:
        scheme: the lower-case scheme of the ``Authorization`` header.
        credential: the rest of the header.

    Returns:
        The account that owns the API key of the header, or None.
    """
    if (frappe.get_request_header("Frappe-Authorization-Source") or "User") != "User":
        return None
    if scheme == "basic":
        try:
            credential = base64.b64decode(credential).decode()
        except ValueError:
            return None
    elif scheme != "token":
        return None
    key = credential.partition(":")[0]
    if not key:
        return None
    return frappe.db.get_value("User", {"api_key": key}, "name")


def password_step(form):
    """
    Args:
        form: the fields of a request to the native sign-in form.

    Returns:
        ``(way, account)`` of the password or of the code that follows it.
    """
    pending = form.get("tmp_id")
    if isinstance(pending, str):
        user = frappe.cache.get_value(f"{pending}_usr", use_local_cache=False)
        if user:
            return "second-factor", user
    return "password", form.get("usr")


def called_function(path, command):
    """
    Args:
        path: the path of the request.
        command: the value of its field ``cmd``.

    Returns:
        The full dotted name of the function the request calls, or "".
    """
    if command:
        return command if isinstance(command, str) else ""
    route = ROUTE.match(path)
    if route is None:
        return ""
    first, second = route.groups()
    return f"{USER_MODULE}.{second}" if first == "User" and second else first


def function_way(name, form, status):
    """
    Args:
        name: the full dotted name of the function a request calls.
        form: the fields of the request.
        status: the HTTP status of its response.

    Returns:
        The way in behind the function, or None when the request tried no
        credential on it.
    """
    if name in WAYS:
        return WAYS[name]
    if name.startswith(CALLBACKS):
        return "sso"
    if name != f"{USER_MODULE}.update_password" or status == 417:
        return None
    if form.get("key"):
        return "reset-key"
    return "password-change"


def refused_header(status):
    """
    Args:
        status: the HTTP status of the response.

    Returns:
        ``(way, account)`` of a refused ``Authorization`` header, or None.
    """
    header = frappe.get_request_header("Authorization", "").split(" ")
    if len(header) != 2 or status != 401:
        return None
    scheme = header[0].lower()
    way = "oauth" if scheme == "bearer" else "api-key"
    return way, key_owner(scheme, header[1])


def way_in(request, status):
    """
    Args:
        request: the request.
        status: the HTTP status of its response.

    Returns:
        ``(way, account)`` of the sign-in the request tries, or None.
    """
    if frappe.local.request_ip is None:
        return refused_header(status)
    form = frappe.form_dict
    command = form.get("cmd")
    if command == "login" or request.path == "/api/method/login":
        return password_step(form)
    if frappe.flags.signin_attempt:
        return frappe.flags.signin_attempt
    account = None if frappe.session.user in GUEST else frappe.session.user
    way = function_way(called_function(request.path, command), form, status)
    step = (way, account) if way else None
    if step and frappe.flags.signin_known:
        return step
    return refused_header(status) or step


@log_only
def after_request(response, request):
    """
    Args:
        response: the response of the request.
        request: the request.
    """
    status = response.status_code
    user = frappe.flags.signin_user
    if not user and status < 400:
        return
    tried = way_in(request, status)
    if user:
        write_line("ok", tried[0] if tried else "other", user)
        tried = refused_header(status)
    if tried:
        write_line("failed", *tried)
