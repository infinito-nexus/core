"""Answer a workstation's opt-out pull for its Sellbird bridge user.

The Authorize and Format Code nodes of ``files/workflows/sellbird-*.json``
run this module; the provisioner prepends its source to their glue, so it
imports only the standard library.
"""

import hashlib
import hmac

READ_PAGE_SIZE = 200
OPTOUT_PATHS = {
    "espocrm": (
        "/api/v1/Lead?select=emailAddress&maxSize={size}"
        "&where[0][type]=isTrue&where[0][attribute]=emailAddressIsOptedOut"
    ),
    "suitecrm": (
        "/legacy/Api/V8/module/Leads?fields[Leads]=email1"
        "&filter[email_opt_out][eq]=1&page[size]={size}"
    ),
}


def bearer_of(headers):
    """Return the bearer token of an ``Authorization`` header, or ``""``.

    Args:
        headers: request headers with any key case.
    """
    for key, value in (headers or {}).items():
        if str(key).lower() == "authorization" and isinstance(value, str):
            scheme, _, token = value.strip().partition(" ")
            if scheme.lower() == "bearer":
                return token.strip()
    return ""


def authorized_user(headers, digests):
    """Return the bridge user whose bearer the request presents.

    Args:
        headers: request headers with any key case.
        digests: ``{name: sha256 hex of the user's bearer}``.

    Returns:
        The user name, or ``None`` for a missing or unknown bearer.
    """
    token = bearer_of(headers)
    if not token:
        return None
    presented = hashlib.sha256(token.encode()).hexdigest()
    found = None
    for name in sorted(digests):
        if hmac.compare_digest(presented, str(digests[name])):
            found = found or name
    return found


def read_request(crm):
    """Return the CRM call that lists opted-out leads.

    Args:
        crm: ``espocrm`` or ``suitecrm``.

    Returns:
        ``{"method", "path"}`` relative to the CRM's base URL.
    """
    return {"method": "GET", "path": OPTOUT_PATHS[crm].format(size=READ_PAGE_SIZE)}


def _addresses(crm, body):
    if crm == "espocrm":
        return [row.get("emailAddress") for row in (body or {}).get("list") or []]
    return [
        ((row.get("attributes") or {}).get("email1"))
        for row in (body or {}).get("data") or []
    ]


def opt_out_list(crm, body):
    """Split the CRM's opted-out entries into addresses and domains.

    Args:
        crm: ``espocrm`` or ``suitecrm``.
        body: the decoded CRM list response.

    Returns:
        ``{"addresses": [...], "domains": [...]}``, lower-cased, sorted and
        without duplicates; an entry without ``@`` counts as a domain.
    """
    entries = {
        str(entry).strip().lower()
        for entry in _addresses(crm, body)
        if isinstance(entry, str) and entry.strip()
    }
    return {
        "addresses": sorted(entry for entry in entries if "@" in entry),
        "domains": sorted(entry for entry in entries if "@" not in entry),
    }


def authorize_items(items, config):
    """Run :func:`authorized_user` over the Authorize node's input.

    Args:
        items: ``[{"json": {"headers": ...}}]`` from the webhook.
        config: ``{"crm", "bearers": {name: sha256 hex}}``.

    Returns:
        ``[{"json": {"status": 200|401, "request"?}}]``.
    """
    user = authorized_user(items[0]["json"].get("headers"), config["bearers"])
    if user is None:
        return [{"json": {"status": 401}}]
    return [{"json": {"status": 200, "request": read_request(config["crm"])}}]


def format_items(items, config):
    """Run :func:`opt_out_list` over the CRM response the Read node returned.

    Args:
        items: ``[{"json": <CRM list response>}]``.
        config: ``{"crm"}``.

    Returns:
        ``[{"json": {"addresses", "domains"}}]``.
    """
    return [{"json": opt_out_list(config["crm"], items[0]["json"])}]
