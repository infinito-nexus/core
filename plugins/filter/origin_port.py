from __future__ import annotations

from http.client import HTTP_PORT, HTTPS_PORT
from urllib.parse import urlsplit

from ansible.errors import AnsibleFilterError


def origin_port(url: str) -> int:
    """
    Args:
        url: an ``https://`` or ``http://`` origin.

    Returns:
        Its explicit port, else the default port of its scheme.
    """
    parts = urlsplit(str(url))
    defaults = {"https": HTTPS_PORT, "http": HTTP_PORT}
    if parts.scheme not in defaults or not parts.hostname:
        raise AnsibleFilterError(f"origin_port: '{url}' is no http(s) origin")
    return parts.port or defaults[parts.scheme]


class FilterModule:
    def filters(self):
        return {"origin_port": origin_port}
