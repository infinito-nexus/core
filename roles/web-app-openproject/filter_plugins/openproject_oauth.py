from urllib.parse import urlsplit

from ansible.errors import AnsibleFilterError

# Doorkeeper ignores the port of an IP-literal loopback redirect (RFC 8252,
# section 7.3), so 127.0.0.1 or ::1 would accept any local port; only the
# hostname keeps the registered port binding.
LOOPBACK_HOST = "localhost"
LOOPBACK_SCHEMES = ("http", "https")
PUBLIC_CLIENT_SCOPES = frozenset({"api_v3"})


def openproject_loopback_redirect_refusal(uri):
    """Return why a redirect URI is not an exact loopback target with a port.

    Args:
        uri: one redirect URI of a public OAuth client.

    Returns:
        An empty string for ``http(s)://localhost:<port>/...`` without
        credentials or fragment, else the reason it is refused.
    """
    if not isinstance(uri, str) or uri != uri.strip() or any(c.isspace() for c in uri):
        return "is not a single URI without whitespace"
    parts = urlsplit(uri)
    if parts.scheme not in LOOPBACK_SCHEMES:
        return f"has scheme {parts.scheme!r}, not http or https"
    if parts.username is not None or parts.password is not None:
        return "carries credentials"
    if parts.fragment:
        return "carries a fragment"
    if parts.hostname != LOOPBACK_HOST:
        return f"names host {parts.hostname!r}, not exactly {LOOPBACK_HOST!r}"
    try:
        port = parts.port
    except ValueError:
        return "names an invalid port"
    if port is None or not 0 < port < 65536:
        return "names no explicit port"
    return ""


def openproject_loopback_clients(clients):
    """Return the public PKCE clients the role registers in Doorkeeper.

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
    records = []
    for uid in sorted(clients):
        client = clients[uid]
        if not str(uid).strip() or not isinstance(client, dict):
            raise AnsibleFilterError(
                f"openproject_loopback_clients: client {uid!r} is not a mapping under a client id"
            )
        name = str(client.get("name") or "").strip()
        if not name:
            raise AnsibleFilterError(
                f"openproject_loopback_clients: client {uid!r} has no name"
            )
        scopes = str(client.get("scopes") or "").split()
        if not scopes or not set(scopes) <= PUBLIC_CLIENT_SCOPES:
            raise AnsibleFilterError(
                f"openproject_loopback_clients: client {uid!r} asks for scopes {scopes!r}, a public client gets only {sorted(PUBLIC_CLIENT_SCOPES)!r}"
            )
        uris = client.get("redirect_uris")
        if not isinstance(uris, list) or not uris:
            raise AnsibleFilterError(
                f"openproject_loopback_clients: client {uid!r} names no redirect URI"
            )
        for uri in uris:
            refusal = openproject_loopback_redirect_refusal(uri)
            if refusal:
                raise AnsibleFilterError(
                    f"openproject_loopback_clients: client {uid!r} redirect {uri!r} {refusal}"
                )
        records.append(
            {
                "uid": str(uid),
                "name": name,
                "scopes": " ".join(scopes),
                "redirect_uri": "\n".join(uris),
            }
        )
    return records


class FilterModule:
    def filters(self):
        return {"openproject_loopback_clients": openproject_loopback_clients}
