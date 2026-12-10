from urllib.parse import urlsplit

from ansible.errors import AnsibleFilterError

LOOPBACK_HOST = "localhost"
LOOPBACK_SCHEMES = ("http", "https")
PUBLIC_CLIENT_SCOPES = frozenset({"api_v3"})


def _port_refusal(parts):
    """
    Args:
        parts: ``urlsplit`` result of a redirect URI.

    Returns:
        An empty string for an explicit port in 1..65535, else the reason.
    """
    try:
        port = parts.port
    except ValueError:
        return "names an invalid port"
    if port is None or not 0 < port < 65536:
        return "names no explicit port"
    return ""


def openproject_loopback_redirect_refusal(uri):
    """
    Args:
        uri: one redirect URI of a public OAuth client.

    Returns:
        An empty string for ``http(s)://localhost:<port>/...`` without
        credentials or fragment, else the reason it is refused.
    """
    if not isinstance(uri, str) or uri != uri.strip() or any(c.isspace() for c in uri):
        return "is not a single URI without whitespace"
    parts = urlsplit(uri)
    refusals = (
        (
            parts.scheme not in LOOPBACK_SCHEMES,
            f"has scheme {parts.scheme!r}, not http or https",
        ),
        (
            parts.username is not None or parts.password is not None,
            "carries credentials",
        ),
        (bool(parts.fragment), "carries a fragment"),
        (
            parts.hostname != LOOPBACK_HOST,
            f"names host {parts.hostname!r}, not exactly {LOOPBACK_HOST!r}",
        ),
    )
    for refused, reason in refusals:
        if refused:
            return reason
    return _port_refusal(parts)


def _refuse(uid, problem):
    raise AnsibleFilterError(f"openproject_loopback_clients: client {uid!r} {problem}")


def _client_redirect_uris(uid, uris):
    """
    Args:
        uid: client id.
        uris: the client's ``redirect_uris`` value.

    Returns:
        ``uris`` once it is a non-empty list of accepted loopback URIs.

    Raises:
        AnsibleFilterError: see ``openproject_loopback_clients``.
    """
    if not isinstance(uris, list) or not uris:
        _refuse(uid, "names no redirect URI")
    for uri in uris:
        refusal = openproject_loopback_redirect_refusal(uri)
        if refusal:
            _refuse(uid, f"redirect {uri!r} {refusal}")
    return uris


def _client_record(uid, client):
    """
    Args:
        uid: client id.
        client: mapping with ``name``, ``scopes`` and ``redirect_uris``.

    Returns:
        The Doorkeeper record of the client.

    Raises:
        AnsibleFilterError: see ``openproject_loopback_clients``.
    """
    if not str(uid).strip() or not isinstance(client, dict):
        _refuse(uid, "is not a mapping under a client id")
    name = str(client.get("name") or "").strip()
    if not name:
        _refuse(uid, "has no name")
    scopes = str(client.get("scopes") or "").split()
    if not scopes or not set(scopes) <= PUBLIC_CLIENT_SCOPES:
        _refuse(
            uid,
            f"asks for scopes {scopes!r}, a public client gets only {sorted(PUBLIC_CLIENT_SCOPES)!r}",
        )
    uris = _client_redirect_uris(uid, client.get("redirect_uris"))
    return {
        "uid": str(uid),
        "name": name,
        "scopes": " ".join(scopes),
        "redirect_uri": "\n".join(uris),
    }


def openproject_loopback_clients(clients):
    """
    Args:
        clients: mapping of client id to ``name``, ``scopes`` and
            ``redirect_uris`` (non-empty list of loopback URIs).

    Returns:
        One record per client, sorted by ``uid``, with ``uid``, ``name``,
        ``scopes`` and ``redirect_uri`` joined by newlines as Doorkeeper
        stores it.

    Raises:
        AnsibleFilterError: a client lacks a name, asks for a scope outside
            ``PUBLIC_CLIENT_SCOPES`` or names a redirect URI that
            ``openproject_loopback_redirect_refusal`` refuses.
    """
    if not isinstance(clients, dict):
        raise AnsibleFilterError(
            "openproject_loopback_clients: expects a mapping of client id to client"
        )
    return [_client_record(uid, clients[uid]) for uid in sorted(clients)]


class FilterModule:
    def filters(self):
        return {"openproject_loopback_clients": openproject_loopback_clients}
