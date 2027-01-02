from __future__ import annotations

import logging
from typing import NamedTuple

from utils import PROJECT_ROOT

from ._scripts import load_script

KEYCLOAK, NEXTCLOUD = "web-app-keycloak", "web-app-nextcloud"
GUARD = PROJECT_ROOT / "roles/web-app-odoo/files/addons/signin_log/guard.py"
CLIENT, CLIENT_6 = "203.0.113.7", "2001:db8:1:2::7"
ODOO_REFUSAL = "Login failed for login:%s from %s"
FORGED_ADDRESS = 'eve" address="192.0.2.9"'
MATRIX_REFUSAL = "Failed password login for user "


class SignIn(NamedTuple):
    """
    Args:
        form: the form of the relay the line has.
        text: the line as the application writes it.
        outcome: how the sign-in ended, empty when the line is about something
            else that belongs to it.
        address: the visitor the line names, empty for none.
    """

    form: str
    text: str
    outcome: str = ""
    address: str = ""


def keycloak(kind: str, more: str, address: str = CLIENT) -> str:
    """
    Args:
        kind: the type of the event.
        more: what follows the address.
        address: the visitor.

    Returns:
        A line of the event log of Keycloak.
    """
    return (
        "2026-12-29 08:26:40,123 WARN  [org.keycloak.events] (executor-thread-1) "
        f'type="{kind}", realmId="a1", realmName="example", clientId="nextcloud", '
        f'userId="null", ipAddress="{address}"{more}'
    )


def odoo(name: str, text: str, *values: object, address: str = CLIENT) -> str:
    """
    Args:
        name: the logger, below ``odoo``.
        text: what it writes, with a place for each value.
        values: the values, a visitor may have chosen them.
        address: the visitor, empty outside a request.

    Returns:
        The line as it leaves the guard of the role.
    """
    record = logging.LogRecord(
        f"odoo.{name}", logging.INFO, __file__, 1, text, values, None
    )
    record.dbname = "odoo"
    load_script(GUARD).LineGuard(8000, 20, lambda: address).filter(record)
    return (
        f"2026-12-29 08:26:40,123 7 INFO {record.dbname} {record.name}: "
        f"{record.getMessage()} "
    )


def synapse(logger: str, address: str, message: str) -> str:
    """
    Args:
        logger: the logger, below ``synapse``.
        address: the visitor, ``-`` when the request is not known.
        message: what it writes.

    Returns:
        A line of the home server of Matrix.
    """
    head = f"2026-12-29 08:26:40,123 - synapse.{logger} - 1234 - WARNING"
    return f"{head} - POST-1 - {address} - {message}"


def answered(status: str, request: str) -> str:
    """
    Args:
        status: the status of the answer, with ``!`` when the visitor left.
        request: method and path.

    Returns:
        The line of a request the home server of Matrix answered.
    """
    return synapse(
        "access.http.8008",
        CLIENT,
        f"{CLIENT} - 8008 - {{None}} Processed request: 0.012sec/0.001sec "
        f"(0.002sec, 0.000sec) (0.001sec/0.002sec/3) 59B {status} "
        f'"{request} HTTP/1.1" "lab-client" [0 dbevts]',
    )


SIGN_INS = (
    SignIn(
        "sign-in",
        'signin result=failed way=password account="alice" address="203.0.113.7"',
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in",
        'signin result=ok account="root" address="2001:db8:1:2::7"',
        "success",
        CLIENT_6,
    ),
    SignIn("sign-in", "signin result=ok way=probe marker", "success"),
    SignIn(
        "sign-in-event",
        '{"event":"login","status":"fail","address":"203.0.113.7","account":"alice"}',
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-event",
        '{"event":"login","status":"success","address":"203.0.113.7"}',
        "success",
        CLIENT,
    ),
    SignIn("sign-in-event", '{"event":"updateUserRoles","status":"success"}'),
    SignIn(
        "sign-in-hook",
        '{"event":"signin_failed","user":"al\\"ice","srcip":"203.0.113.7"}',
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-hook",
        '{"event":"signin_succeeded","user":"alice","srcip":"203.0.113.7"}',
        "success",
        CLIENT,
    ),
    SignIn(
        "sign-in-report",
        '{"event":"user-login-failed","address":"203.0.113.7","account":"alice"}',
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-report",
        '{"event":"second-factor-asked","address":"203.0.113.7","account":"alice"}',
        "",
        CLIENT,
    ),
    SignIn(
        "sign-in-audit",
        '{"level":1,"app":"admin_audit","remoteAddr":"203.0.113.7","user":"--",'
        '"method":"POST","scriptName":"/index.php","reqId":"a1",'
        '"message":"Login failed: \\"erika\\""}',
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-audit",
        '{"level":1,"app":"admin_audit","remoteAddr":"203.0.113.7","user":"erika",'
        '"method":"POST","scriptName":"/index.php","reqId":"a1",'
        '"message":"User created: \\"max\\""}',
        "",
        CLIENT,
    ),
    SignIn(
        "sign-in-module",
        odoo("addons.base.models.res_users", ODOO_REFUSAL, "alice", "10.0.0.2"),
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-module",
        odoo("addons.base.models.res_users", ODOO_REFUSAL, FORGED_ADDRESS, "-"),
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-module",
        odoo(
            "addons.base.models.res_users",
            ODOO_REFUSAL,
            FORGED_ADDRESS,
            "-",
            address="",
        ),
        "failure",
    ),
    SignIn(
        "sign-in-module",
        odoo(
            "addons.signin_log.hooks",
            "signin result=failed way=%s account=%r",
            "rpc",
            "alice",
            address=CLIENT_6,
        ),
        "failure",
        CLIENT_6,
    ),
    SignIn(
        "sign-in-handler",
        synapse("handlers.auth", CLIENT, f"{MATRIX_REFUSAL}@bob:matrix.example"),
        "",
        CLIENT,
    ),
    SignIn(
        "sign-in-handler",
        synapse("handlers.auth", "-", f"{MATRIX_REFUSAL}@bob:matrix.example"),
    ),
    SignIn(
        "sign-in-route",
        answered("403", "POST /_matrix/client/v3/login"),
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-route",
        answered("403!", "POST /_matrix/client/r0/login"),
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-route",
        answered("200", "POST /_matrix/client/v3/login"),
        "success",
        CLIENT,
    ),
    SignIn(
        "sign-in-route",
        answered("200", "GET /_matrix/client/v3/login"),
        "",
        CLIENT,
    ),
    SignIn(
        "sign-in-route",
        answered("403", "POST /_matrix/client/v3/register"),
        "",
        CLIENT,
    ),
    SignIn(
        "sign-in-request",
        '{"message": "203.0.113.7:0 - \\"POST /v2/login HTTP/1.1\\" 401", '
        '"level": "INFO"}',
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-request",
        '{"message": "203.0.113.7:0 - \\"GET /login HTTP/1.1\\" 200", "level": "INFO"}',
        "",
        CLIENT,
    ),
    SignIn(
        "sign-in-router",
        "2026/12/29 08:26:40 ...ers/web/auth/auth.go:211:SignInPost() [W] Failed "
        "authentication attempt for alice from 203.0.113.7:51234: user does not exist",
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-router",
        "2026/12/29 08:26:40 services/auth/basic.go:1:Verify() [W] Failed "
        "authentication attempt from [2001:db8:1:2::7]:51234",
        "failure",
        CLIENT_6,
    ),
    SignIn(
        "sign-in-router",
        "2026/12/29 08:26:40 ...ers/web/auth/auth.go:211:SignInPost() [W] Failed "
        "authentication attempt for mara stein from 203.0.113.7:0: user does not "
        "exist [uid: 0, name: mara stein]",
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-router-rest",
        " from 203.0.113.7:0: user's password is invalid [uid: 1, name: alice]",
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-router-rest",
        "\talice from [2001:db8:1:2::7]:0: user does not exist [uid: 0, name: ",
        "failure",
        CLIENT_6,
    ),
    SignIn(
        "sign-in-field",
        '{"severity":"INFO","time":"2026-12-29T08:26:40.123Z","pid":7,'
        '"message":"Failed Login: username=alice ip=203.0.113.7"}',
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-method",
        "2026-12-29 08:26:40.123+0000 [id=42]\tINFO\tsign-in#refused: "
        'account="alice" address=203.0.113.7',
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-method",
        "2026-12-29 08:26:40.123+0000 [id=42]\tINFO\tsign-in#created: "
        'account="alice" address=-',
    ),
    SignIn(
        "sign-in-logger",
        "W, [2026-12-29T08:26:40.123456 #7]  WARN -- : [a1b2-c3] [203.0.113.7] "
        'Failed login for "alice" from 203.0.113.7 at 2026-12-29 08:26:40 UTC: '
        "invalid API credentials",
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-logger",
        "W, [2026-12-29T08:26:40.123456 #7]  WARN -- : [a1b2-c3] [2001:db8:1:2::7] "
        'Failed login for "alice" from 2001:db8:1:2::7: the second factor is wrong',
        "failure",
        CLIENT_6,
    ),
    SignIn(
        "sign-in-warning",
        '{"message":"Refused sign-in","context":{"address":"203.0.113.7",'
        '"user":"alice"},"level":300,"level_name":"WARNING","channel":"production",'
        '"datetime":"2026-12-29T08:26:40.123456+00:00","extra":{}}',
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-database",
        "2026-12-29 08:26:40.123 UTC [77] 203.0.113.7 FATAL:  password "
        'authentication failed for user "alice"',
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-server",
        "2026-12-29  8:26:40 12 [Warning] Access denied for user 'alice'@'203.0.113.7' "
        "(using password: YES)",
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-server",
        "2026-12-29  8:26:40 12 [Warning] Access denied for user "
        "'eve'@'192.0.2.9' (using password: NO)'@'203.0.113.7' (using password: YES)",
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-mail",
        "2026-12-24T05:33:03Z INFO Authentication failed (auth.failed) "
        'listenerId = "http", domain = "remoteIp = 192.0.2.9, ", '
        'reason = "Domain not found", remoteIp = 203.0.113.7',
        "failure",
        CLIENT,
    ),
    SignIn(
        "sign-in-directory",
        "6951a1b0.0a1b2c3d 0x7f01 conn=1003 op=0 RESULT tag=97 err=49 "
        "qtime=0.000008 etime=0.000123 text=",
        "failure",
    ),
    SignIn(
        "sign-in-realm",
        keycloak("LOGIN_ERROR", ', error="invalid_redirect_uri"'),
        "",
        CLIENT,
    ),
    SignIn(
        "sign-in-realm",
        keycloak("RESET_PASSWORD_ERROR", ', error="user_not_found"'),
        "",
        CLIENT,
    ),
    SignIn(
        "sign-in-realm",
        keycloak("LOGIN_ERROR", ', error="invalid_user_credentials"'),
        "failure",
        CLIENT,
    ),
    SignIn("sign-in-realm", keycloak("LOGIN", ""), "success", CLIENT),
    SignIn("sign-in-realm", keycloak("CODE_TO_TOKEN", ""), "", CLIENT),
)
