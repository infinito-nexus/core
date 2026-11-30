from __future__ import annotations

import base64
import http.client
import json
import time
from typing import TYPE_CHECKING

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from cli.contributing.update.apps.keys import app_page
from cli.contributing.update.apps.spec import (
    API_URL,
    API_VERSION,
    JWT_BACKDATE_SECONDS,
    JWT_LIFETIME_SECONDS,
    AppRequestError,
)

if TYPE_CHECKING:
    from cli.contributing.update.apps.api import Setup


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def app_jwt(key: bytes, client_id: str) -> str:
    """
    Args:
        key: the App's PEM private key, as ``read_private_key`` validated it.
        client_id: the App's Client ID, the JWT issuer.

    Returns:
        an RS256 App JWT valid for nine minutes; never printed.
    """
    private = load_pem_private_key(key, password=None)
    if not isinstance(private, rsa.RSAPrivateKey):
        raise SystemExit("the App key is no RSA private key")
    now = int(time.time())
    header = b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = {
        "iat": now - JWT_BACKDATE_SECONDS,
        "exp": now + JWT_LIFETIME_SECONDS,
        "iss": client_id,
    }
    signing_input = f"{header}.{b64url(json.dumps(claims).encode())}"
    signature = private.sign(
        signing_input.encode(), padding.PKCS1v15(), hashes.SHA256()
    )
    return f"{signing_input}.{b64url(signature)}"


def call(
    setup: Setup, slug: str, method: str, path: str, bearer: str, body: dict | None
) -> tuple[int, bytes]:
    """
    Args:
        setup: the run's state.
        slug: the App the request acts as.
        method: the HTTP method.
        path: REST path below ``API_URL``.
        bearer: the App JWT or installation token; never printed.
        body: the JSON body, ``None`` for none.

    Returns:
        the response status and body.

    Raises:
        AppRequestError: the request did not reach GitHub, broke off, or was
            refused for leaving ``API_URL`` or for a redirect.
    """
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {bearer}",
        "X-GitHub-Api-Version": API_VERSION,
        "User-Agent": "apps-setup",
    }
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    endpoint = f"{API_URL}/{path.partition('?')[0]}"
    try:
        return setup.http(method, f"{API_URL}/{path}", headers, data)
    except (OSError, http.client.HTTPException, AppRequestError) as exc:
        reason = getattr(exc, "reason", None) or str(exc) or type(exc).__name__
        raise AppRequestError(
            f"{method} {endpoint} as {slug} failed: {reason}"
        ) from exc


def prove_coverage(setup: Setup, slug: str, key: bytes, client_id: str) -> None:
    """
    Args:
        setup: the run's state; *slug* joins ``setup.proven`` once proven.
        slug: the App whose installation must cover ``setup.repo``.
        key: the App's private key.
        client_id: the App's Client ID.

    Raises:
        SystemExit: the key and Client ID belong to another App, the App has
            no installation on the owner, or its installation cannot mint a
            token for ``setup.repo``.
    """
    jwt = app_jwt(key, client_id)
    install = f"{app_page(setup.org, slug)}/installations"
    status, body = call(setup, slug, "GET", "app", jwt, None)
    if status != 200:
        raise SystemExit(
            f"GitHub refused the key and Client ID for {slug}: HTTP {status}"
        )
    owner_app = json.loads(body).get("slug")
    if owner_app != slug:
        raise SystemExit(
            f"the key and Client ID belong to the App {owner_app}, not to {slug}"
        )
    status, body = call(setup, slug, "GET", "app/installations?per_page=100", jwt, None)
    if status != 200:
        raise SystemExit(f"{slug} could not list its installations: HTTP {status}")
    owner = setup.org.lower()
    found = next(
        (
            i
            for i in json.loads(body)
            if str((i.get("account") or {}).get("login", "")).lower() == owner
        ),
        None,
    )
    if found is None:
        raise SystemExit(f"{slug} is not installed on {setup.org}: open {install}")
    status, body = call(
        setup,
        slug,
        "POST",
        f"app/installations/{found['id']}/access_tokens",
        jwt,
        {"repositories": [setup.name]},
    )
    if status in (404, 422):
        raise SystemExit(
            f"{slug} is not installed on {setup.repo}: open {install}, press "
            f"'Configure' next to {setup.org}, pick {setup.name}, press 'Save'"
        )
    if status != 201:
        raise SystemExit(
            f"{slug} could not mint a token for {setup.repo}: HTTP {status}"
        )
    token = json.loads(body)["token"]
    try:
        status, _ = call(setup, slug, "DELETE", "installation/token", token, None)
        failure = None if status == 204 else f"HTTP {status}"
    except AppRequestError as exc:
        failure = str(exc)
    if failure is not None:
        setup.say(
            f"   could not revoke the probe token of {slug} ({failure}); "
            "it expires within an hour"
        )
    setup.proven.add(slug)
    setup.say(f"   proved that {slug} can mint a token for {setup.repo}")
