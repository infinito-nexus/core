"""Args:
<mode>: ``isolation`` logs in to <role> and reads every <path> with its
    token; ``logins`` logs in to <role> and to every further role.
<origin>: the OpenBao origin of the task.
<cafile>: the CA file a TLS origin is checked with beside the system store
    when the task's ``BAO_CACERT`` names no file; a path that is no file adds
    none.
<role>: the first jwt role the task token logs in to.
<path>: for ``isolation`` an API path below ``/v1/``, for ``logins`` a
    further role.

Returns:
    The exit code. The task output holds only ``PROBE`` lines and never a
    value read: ``env <name>`` per task variable, ``login failed <status>``
    and ``status <path> <status>`` for ``isolation``, ``login <role>
    <status>`` for ``logins``.
"""

from __future__ import annotations

import http.client
import json
import os
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

MODES = ("isolation", "logins")
PROXY_ENV = "EGRESS_PROXY"
CA_ENV = "BAO_CACERT"
TASK_JWT_ENV = "SEMAPHORE_JWT"
LOGIN_PATH = "auth/jwt/login"
REVOKE_PATH = "auth/token/revoke-self"
TIMEOUT_SECONDS = 30
NO_ANSWER_STATUS = "000"


class ProbeError(Exception):
    """Args:
    message: why OpenBao gave no answer, never a value the probe read.
    """


class _Unfollowed(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def opener(cafile, env):
    """Args:
        cafile: see the module.
        env: the task environment, holding ``EGRESS_PROXY`` and ``BAO_CACERT``.

    Returns:
        The ``open`` of an opener that sends every call through
        ``EGRESS_PROXY`` when the environment names one, as
        ``utils.openbao_client`` sends a task's own calls, and straight to the
        origin otherwise; it follows no redirect.
    """
    context = ssl.create_default_context()
    for candidate in (env.get(CA_ENV), cafile):
        if candidate and Path(candidate).is_file():
            context.load_verify_locations(cafile=candidate)
            break
    proxy = env.get(PROXY_ENV)
    route = {"http": f"http://{proxy}", "https": f"http://{proxy}"} if proxy else {}
    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=context),
        urllib.request.ProxyHandler(route),
        _Unfollowed,
    ).open


def call(open_url, origin, method, path, token=None, body=None):
    """Args:
        open_url: see ``opener``.
        origin: the OpenBao origin.
        method: the HTTP method.
        path: the API path below ``/v1/``.
        token: the OpenBao token the call carries, or None.
        body: the JSON body, or None.

    Returns:
        The HTTP status and the JSON object of the answer, empty when none.

    Raises:
        ProbeError: OpenBao gave no answer.
    """
    headers = {"X-Vault-Token": token} if token else {}
    payload = None
    if body is not None:
        payload = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(  # noqa: S310 - the OpenBao origin the spec hands over, http or https
        f"{origin.rstrip('/')}/v1/{path}", data=payload, headers=headers, method=method
    )
    try:
        with open_url(request, timeout=TIMEOUT_SECONDS) as answer:
            status, raw = answer.status, answer.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read()
    except (OSError, http.client.HTTPException) as error:
        reason = getattr(error, "reason", None) or type(error).__name__
        raise ProbeError(
            f"OpenBao at {origin} gave no answer to {method} /v1/{path} ({reason})"
        ) from None
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {}
    return status, data if isinstance(data, dict) else {}


def login(open_url, origin, env, role):
    """Args:
        open_url: see ``opener``.
        origin: the OpenBao origin.
        env: the task environment, holding ``SEMAPHORE_JWT``.
        role: the jwt role.

    Returns:
        The HTTP status of the login and its token, None unless it is 200.
    """
    status, answer = call(
        open_url,
        origin,
        "POST",
        LOGIN_PATH,
        body={"role": role, "jwt": env.get(TASK_JWT_ENV, "")},
    )
    token = (answer.get("auth") or {}).get("client_token") if status == 200 else None
    return status, token


def isolation(open_url, origin, env, role, paths, out):
    """Args:
        open_url: see ``opener``.
        origin: the OpenBao origin.
        env: the task environment.
        role: the jwt role whose token reads every path.
        paths: the API paths below ``/v1/``.
        out: where the ``PROBE`` lines go.

    Returns:
        The exit code: 1 when the login gave no token.
    """
    for name in sorted(env):
        print(f"PROBE env {name}", file=out)
    status, token = login(open_url, origin, env, role)
    if not token:
        print(f"PROBE login failed {status}", file=out)
        return 1
    try:
        for path in paths:
            try:
                status = call(open_url, origin, "GET", path, token)[0]
            except ProbeError:
                status = NO_ANSWER_STATUS
            print(f"PROBE status {path} {status}", file=out)
    finally:
        revoke(open_url, origin, token)
    return 0


def revoke(open_url, origin, token):
    """Args:
        open_url: see ``opener``.
        origin: the OpenBao origin.
        token: the token to revoke; an unanswered call leaves it to its TTL.
    """
    try:
        call(open_url, origin, "POST", REVOKE_PATH, token)
    except ProbeError:
        return


def logins(open_url, origin, env, roles, out):
    """Args:
        open_url: see ``opener``.
        origin: the OpenBao origin.
        env: the task environment.
        roles: the jwt roles the task token logs in to, each token revoked.
        out: where the ``PROBE`` lines go.

    Returns:
        The exit code.
    """
    for role in roles:
        status, token = login(open_url, origin, env, role)
        print(f"PROBE login {role} {status}", file=out)
        if token:
            revoke(open_url, origin, token)
    return 0


def main(argv, env, out, err, open_url=None):
    """Args:
        argv: the command line after the script name, see the module.
        env: the task environment.
        out: where the ``PROBE`` lines go.
        err: where a failure goes.
        open_url: see ``opener``; None builds it from <cafile> and ``env``.

    Returns:
        The exit code.
    """
    if (
        len(argv) < 3
        or argv[0] not in MODES
        or (argv[0] == "isolation" and len(argv) < 4)
    ):
        print(
            f"openbao_probe.py: expects {'|'.join(MODES)} <origin> <cafile> <role> ...",
            file=err,
        )
        return 2
    mode, origin, cafile, *rest = argv
    open_url = open_url or opener(cafile, env)
    try:
        code = (
            isolation(open_url, origin, env, rest[0], rest[1:], out)
            if mode == "isolation"
            else logins(open_url, origin, env, rest, out)
        )
    except ProbeError as error:
        print(f"openbao_probe.py: {error}", file=err)
        return 1
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], os.environ, sys.stdout, sys.stderr))
