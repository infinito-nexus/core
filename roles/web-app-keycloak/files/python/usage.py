from __future__ import annotations

import ipaddress
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# nocheck: project-root-import  the role starts this script by path with ansible_playbook_python, so only its own folder is on sys.path; the origin policy lives in utils.tls.client of the core tree, four folders up
sys.path.insert(1, str(Path(__file__).resolve().parents[4]))

from utils.tls.client import checked_origin, pinned_connection

TIMEOUT = 30
PAGE = 100
REQUEST_KEYS = frozenset(
    {
        "enabled",
        "host",
        "url",
        "domain",
        "workspace_domain",
        "realm",
        "client_id",
        "secret",
        "admin",
        "self_signed",
        "ca",
        "result_dir",
    }
)
HOST = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.:_-]{0,252}$")


class UsageError(Exception):
    pass


def opener(*handlers: urllib.request.BaseHandler) -> urllib.request.OpenerDirector:
    """
    Args:
        *handlers: the handlers that open a URL.

    Returns:
        An opener that follows no redirect and raises on every answer outside 2xx.
    """
    director = urllib.request.OpenerDirector()
    for handler in (
        *handlers,
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPErrorProcessor(),
    ):
        director.add_handler(handler)
    return director


class PinnedHandler(urllib.request.AbstractHTTPHandler):
    """
    Args:
        origin: the Keycloak origin, one ``checked_origin`` accepts.
        connect: takes the socket timeout and returns a connection to ``origin``.
    """

    def __init__(self, origin: str, connect) -> None:
        super().__init__()
        self.origin = origin.rstrip("/")
        self.connect = connect

    def pinned_open(self, req: urllib.request.Request):
        parts = urllib.parse.urlsplit(req.full_url)
        if f"{parts.scheme}://{parts.netloc}" != self.origin:
            raise UsageError(f"{parts.netloc} lies outside the Keycloak origin")
        return self.do_open(lambda host, timeout: self.connect(timeout), req)

    http_open = https_open = pinned_open
    http_request = https_request = urllib.request.AbstractHTTPHandler.do_request_


def origin_opener(request: dict) -> urllib.request.OpenerDirector:
    """
    Args:
        request: the validated request; ``url`` is the Keycloak origin,
            ``host`` the pinned address of its server and ``ca`` the PEM of
            the target CA trusted instead of the system store, or empty.

    Returns:
        An opener whose every request runs through a ``CONNECT`` tunnel of
        ``EGRESS_PROXY`` to ``host``, with the origin's name as ``Host`` and,
        for https, as SNI and certificate name, TLS 1.2 or newer. Plain http
        opens only for the http origin of a network without TLS.
    """
    proxy = os.environ.get("EGRESS_PROXY", "")
    if not proxy:
        raise UsageError("EGRESS_PROXY names no egress proxy of the workspace")
    context = ssl.create_default_context(cadata=request["ca"] or None)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    origin = request["url"]
    return opener(
        PinnedHandler(
            origin,
            lambda timeout: pinned_connection(
                origin, request["host"], proxy, context, timeout
            ),
        )
    )


def active(user: dict, admin: str) -> bool:
    """
    Args:
        user: one user representation of the realm.
        admin: the username of the master realm's technical administrator.

    Returns:
        Whether the user is an enabled person: no service account and not
        the technical administrator.
    """
    return (
        user.get("enabled") is True
        and not user.get("serviceAccountClientId")
        and str(user.get("username", "")).lower() != admin.lower()
    )


def fetch(director: urllib.request.OpenerDirector, request: urllib.request.Request):
    """
    Args:
        director: the opener every request goes through.
        request: the request.

    Returns:
        The decoded JSON body.
    """
    try:
        with director.open(request, timeout=TIMEOUT) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        error.close()
        path = urllib.parse.urlsplit(request.full_url).path
        raise UsageError(f"{request.get_method()} {path}: HTTP {error.code}") from None


def count(request: dict, director: urllib.request.OpenerDirector) -> int:
    """
    Args:
        request: the validated request.
        director: the opener every request goes through.

    Returns:
        The number of active people of the realm, read page by page.
    """
    realm = urllib.parse.quote(request["realm"], safe="")
    origin = request["url"].rstrip("/")
    form = urllib.parse.urlencode(
        {
            "grant_type": "client_credentials",
            "client_id": request["client_id"],
            "client_secret": request["secret"],
        }
    ).encode()
    token = fetch(
        director,
        urllib.request.Request(  # noqa: S310 https origin checked in main()
            f"{origin}/realms/{realm}/protocol/openid-connect/token",
            data=form,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        ),
    )["access_token"]
    total = 0
    first = 0
    while True:
        query = urllib.parse.urlencode(
            {"first": first, "max": PAGE, "briefRepresentation": "false"}
        )
        page = fetch(
            director,
            urllib.request.Request(  # noqa: S310 https origin checked in main()
                f"{origin}/admin/realms/{realm}/users?{query}",
                headers={"Authorization": f"Bearer {token}"},
                method="GET",
            ),
        )
        total += sum(1 for user in page if active(user, request["admin"]))
        if len(page) < PAGE:
            return total
        first += len(page)


def validated(raw: str) -> dict:
    """
    Args:
        raw: the request text from standard input.

    Returns:
        The request with ``enabled`` as a boolean.
    """
    request = json.loads(raw)
    if not isinstance(request, dict) or set(request) != REQUEST_KEYS:
        raise UsageError("the request does not hold exactly the usage fields")
    if not HOST.match(str(request["host"])):
        raise UsageError("the host is malformed")
    request["enabled"] = str(request["enabled"]).lower() == "true"
    request["self_signed"] = str(request["self_signed"]).lower() == "true"
    if request["enabled"]:
        require_origin(request)
        require_pinned_address(request)
        require_workspace_domain(request)
        require_staged_ca(request)
    return request


def require_origin(request: dict) -> None:
    """
    Args:
        request: the request of an enabled host.

    Raises:
        UsageError: ``url`` is no origin ``checked_origin`` accepts.
    """
    try:
        checked_origin(str(request["url"]))
    except ValueError:
        raise UsageError(
            "the Keycloak origin is no https origin and no http origin "
            "of a network without TLS"
        ) from None


def require_pinned_address(request: dict) -> None:
    """
    Args:
        request: the request of an enabled host.

    Raises:
        UsageError: ``host`` is a name, not the pinned address of a target.
    """
    try:
        ipaddress.ip_address(str(request["host"]))
    except ValueError:
        raise UsageError("the host is no pinned address of WORKSPACE_TARGETS") from None


def require_workspace_domain(request: dict) -> None:
    """
    Args:
        request: the request of an enabled host.

    Raises:
        UsageError: the staged ``domain`` does not lie under ``workspace_domain``.
    """
    workspace_domain = str(request["workspace_domain"]).lower()
    if not workspace_domain or not str(request["domain"]).lower().endswith(
        f".{workspace_domain}"
    ):
        raise UsageError(
            f"the workspace inventory stages no DOMAIN_PRIMARY under "
            f"{workspace_domain} for this host"
        )


def require_staged_ca(request: dict) -> None:
    """
    Args:
        request: the request of an enabled host.

    Raises:
        UsageError: a self-signed host comes without a staged ``ca``.
    """
    if request["self_signed"] and not str(request["ca"]).strip():
        raise UsageError(
            "the workspace inventory stages no WORKSPACE_TARGET_CA "
            "for this self-signed host"
        )


def reason_of(error: Exception) -> str:
    """
    Args:
        error: what ended the count.

    Returns:
        Its reason without a request value: a refusal as it reads, a network
        or TLS failure with its class and the socket's own message, any other
        error by its class alone.
    """
    if isinstance(error, UsageError):
        return str(error)
    if isinstance(error, OSError):
        detail = getattr(error, "reason", None) or error.strerror or error
        return f"{type(error).__name__}: {detail}"
    return type(error).__name__


def main(argv: list[str], stdin=sys.stdin) -> int:
    """
    Args:
        argv: the command line; takes no argument.
        stdin: one JSON object: ``enabled`` (the host's usage client switch),
            ``host`` (the inventory host, the pinned address of a
            ``WORKSPACE_TARGETS`` pair), ``url`` (the origin of Keycloak,
            one ``checked_origin`` accepts), ``domain`` (the host's staged
            ``DOMAIN_PRIMARY``), ``workspace_domain`` (``ws-<id>.<zone>``,
            which ``domain`` has to lie under), ``realm`` (the application
            realm), ``client_id`` and ``secret`` (the usage client, the
            secret empty while it is off), ``admin`` (the master realm's
            technical administrator), ``self_signed`` (the host's
            ``TLS_MODE`` is ``self_signed``), ``ca`` (the PEM of the staged
            target CA, required while ``self_signed``, else empty) and
            ``result_dir``. ``EGRESS_PROXY`` of the environment names the
            proxy every call tunnels through.

    Returns:
        The exit code; 0 after ``<result_dir>/<host>.json`` received
        ``host``, ``realm`` and ``active_users``, null without a call while
        the client is off, and one ``usage`` line went to standard output;
        1 with the reason, never the secret, on standard error.
    """
    if len(argv) != 1:
        print("usage.py: takes no argument", file=sys.stderr)
        return 1
    try:
        request = validated(stdin.read())
        active_users = (
            count(request, origin_opener(request)) if request["enabled"] else None
        )
    except (UsageError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"usage.py: {reason_of(error)}", file=sys.stderr)
        return 1
    result = {
        "host": request["host"],
        "realm": request["realm"],
        "active_users": active_users,
    }
    Path(request["result_dir"], f"{request['host']}.json").write_text(
        json.dumps(result), encoding="utf-8"
    )
    print(
        f"usage host={request['host']} realm={request['realm']} active_users={active_users}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
