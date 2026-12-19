from __future__ import annotations

import base64
import functools
import json
from dataclasses import replace
from typing import TYPE_CHECKING

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from utils.github.rest import Rest

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

PAGE = 100
CLIENT_ID = "ROLES_APP_CLIENT_ID"
PRIVATE_KEY = "ROLES_APP_PRIVATE_KEY"
TIMEOUT = 60


def roles_app(environ: Mapping[str, str], now: int) -> Rest | None:
    """
    Args:
        environ: the environment holding the client ID and private key of
            the GitHub App "Infinito.Nexus Roles".
        now: the current Unix time.

    Returns:
        A client carrying the App JWT, or ``None`` when either is unset.
    """
    client_id, private_key = environ.get(CLIENT_ID), environ.get(PRIVATE_KEY)
    if not client_id or not private_key:
        return None
    return Rest(token=app_jwt(client_id, private_key, now), timeout=TIMEOUT)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def app_jwt(client_id: str, private_key: str, now: int) -> str:
    """
    Args:
        client_id: the client ID of the GitHub App.
        private_key: its PEM private key.
        now: the current Unix time.

    Returns:
        The RS256 JWT GitHub accepts as the App's identity for nine minutes.

    Raises:
        TypeError: *private_key* is no RSA key.
    """
    key = serialization.load_pem_private_key(private_key.encode("utf-8"), None)
    if not isinstance(key, rsa.RSAPrivateKey):
        raise TypeError("the GitHub App private key must be an RSA key")
    header = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode("utf-8"))
    claims = {"iat": now - 60, "exp": now + 540, "iss": client_id}
    payload = _b64(json.dumps(claims).encode("utf-8"))
    signed = f"{header}.{payload}".encode("ascii")
    signature = key.sign(signed, padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{payload}.{_b64(signature)}"


def paged(fetch: Callable[[int], list[dict]]) -> list[dict]:
    """
    Args:
        fetch: returns the items of one page, counted from 1.

    Returns:
        The items of every page up to the first short one.
    """
    items: list[dict] = []
    page = 1
    while True:
        batch = fetch(page)
        items.extend(batch)
        if len(batch) < PAGE:
            return items
        page += 1


def installation_rest(app: Rest, installation: int) -> Rest:
    """
    Args:
        app: a client carrying the App JWT.
        installation: the installation id.

    Returns:
        A client carrying a token of that installation.
    """
    answer = app.post(f"app/installations/{installation}/access_tokens", {})
    return replace(app, token=answer["token"])


def repository_rest(app: Rest, slug: str) -> Rest:
    """
    Args:
        app: a client carrying the App JWT.
        slug: ``<owner>/<repo>`` of a repository that installed the App.

    Returns:
        A client carrying a token of the installation covering *slug*.
    """
    installation = app.get(f"repos/{slug}/installation")
    return installation_rest(app, int(installation["id"]))


def installed_repositories(app: Rest) -> dict[str, Rest]:
    """
    Args:
        app: a client carrying the App JWT.

    Returns:
        ``<owner>/<repo>`` of every repository that installed the App, with
        a client of its installation.
    """
    out: dict[str, Rest] = {}
    installations = paged(
        lambda page: app.get(f"app/installations?per_page={PAGE}&page={page}")
    )
    for installation in installations:
        rest = installation_rest(app, int(installation["id"]))
        repositories = paged(functools.partial(_repository_page, rest))
        out.update({repository["full_name"]: rest for repository in repositories})
    return out


def _repository_page(rest: Rest, page: int) -> list[dict]:
    answer = rest.get(f"installation/repositories?per_page={PAGE}&page={page}")
    return answer["repositories"]
