"""The address an accepted invitation returns to.

Keycloak sends an invitee to the ``baseUrl`` of the client the invitation names and
compares it with nothing, so this filter holds it against the redirect URIs.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote, urlsplit

from ansible.errors import AnsibleFilterError

CONFIG_PATH = "services.semaphore.workspaces"
CHARACTERS = r"[A-Za-z0-9._~%!$&'()*+,;=:@/-]"
ADDRESS = re.compile(
    rf"https?://[A-Za-z0-9.-]+(:[0-9]+)?(/{CHARACTERS}*)?(\?({CHARACTERS}|\?)*)?"
)


def allows(redirect_uri: str, url: str) -> bool:
    """
    Args:
        redirect_uri: an entry of ``redirectUris``, exact or ending in ``*``.
        url: an address that matches ``ADDRESS``.

    Returns:
        Whether the entry covers the address.
    """
    if not redirect_uri.endswith("*"):
        return url == redirect_uri
    prefix, address = redirect_uri[:-1], url.partition("?")[0]
    return address.startswith(prefix) or f"{address}/" == prefix


def covered(url: str, allowed: list[str]) -> bool:
    """
    Args:
        url: the wanted address.
        allowed: the ``redirectUris`` of the client.

    Returns:
        Whether it is a plain address that one of the entries covers.
    """
    if not ADDRESS.fullmatch(url):
        return False
    segments = unquote(urlsplit(url).path).split("/")
    if any(segment in (".", "..") for segment in segments):
        return False
    return any(allows(entry, url) for entry in allowed)


def kc_invite_return(
    clients: list[dict[str, Any]], client_id: str, url: str, managed: list[str]
) -> list[dict[str, Any]]:
    """
    Args:
        clients: the clients of the realm dictionary.
        client_id: ``invite_client_id``, the client an invitation names.
        url: ``invite_url``, where an accepted invitation returns to.
        managed: the ids of the clients the deploy writes to an existing realm.

    Returns:
        The clients, that one with ``url`` as its ``baseUrl``.

    Raises:
        AnsibleFilterError: the deploy writes no such client, or none of its
            redirect URIs covers the address.
    """
    found = [c for c in clients if c["clientId"] == client_id and client_id in managed]
    if not found:
        raise AnsibleFilterError(
            f"{CONFIG_PATH}.invite_url is {url!r}, but {CONFIG_PATH}.invite_client_id "
            f"is {client_id!r}, which no deployed application declares under "
            "services.sso.oidc.clients"
        )
    allowed = found[0]["redirectUris"]
    if not covered(url, allowed):
        raise AnsibleFilterError(
            f"{CONFIG_PATH}.invite_url is {url!r}, which is no address the client "
            f"{client_id!r} allows: {', '.join(allowed)}"
        )
    return [
        {**client, "baseUrl": url} if client["clientId"] == client_id else client
        for client in clients
    ]


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {"kc_invite_return": kc_invite_return}
