"""
Inputs:
    The request as JSON on standard input; the keys are read from the
    environment of the LiteLLM container.

Outputs:
    ``{variable: verdict}`` on standard output: the variable names and one of
    ``alive``, ``dead`` or ``unknown``, nothing else.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ALIVE = "alive"
DEAD = "dead"
UNKNOWN = "unknown"
DEAD_STATUSES = (401, 403)
ANTHROPIC_VERSION = "2023-06-01"


def headers(auth, key):
    """
    Args:
        auth: ``x-api-key`` (Anthropic) or ``bearer`` (OpenAI, OpenRouter).
        key: the key value.

    Returns:
        The request headers that present *key* the way the provider expects.

    Raises:
        ValueError: an unknown auth scheme.
    """
    if auth == "x-api-key":
        return {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}
    if auth == "bearer":
        return {"Authorization": f"Bearer {key}"}
    raise ValueError(f"unknown probe auth {auth!r}")


def verdict(status):
    """
    Args:
        status: the HTTP status the provider answered, or None when no answer
            arrived.

    Returns:
        ``alive`` for a 2xx, ``dead`` for 401/403, ``unknown`` for anything
        else, so a rate limit or an outage never flips a key.
    """
    if status is None:
        return UNKNOWN
    if 200 <= status < 300:
        return ALIVE
    if status in DEAD_STATUSES:
        return DEAD
    return UNKNOWN


def fetch_status(url, request_headers, timeout):
    """
    Args:
        url: the listing endpoint.
        request_headers: headers carrying the key.
        timeout: seconds before the request is abandoned.

    Returns:
        The HTTP status, or None when the provider could not be reached.
    """
    request = urllib.request.Request(url, headers=request_headers, method="GET")  # noqa: S310  # nocheck: clean.tool-pragma -- ruff S310, the URL is the provider https origin from the role config  # fmt: skip
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310  # nocheck: clean.tool-pragma -- ruff S310, the URL is the provider https origin from the role config  # fmt: skip
            return response.status
    except urllib.error.HTTPError as error:
        return error.code
    except (urllib.error.URLError, OSError, ValueError):
        return None


def probe(request, environ, fetch=None):
    """
    Args:
        request: ``{timeout, probes: {provider: {url, auth}}, keys: [{env,
            provider}]}``.
        environ: where the key values are read from, by variable name.
        fetch: ``(url, headers, timeout) -> status | None``; None asks the
            provider over HTTPS.

    Returns:
        ``{env: verdict}`` for every requested key; a variable that holds no
        value is ``unknown``, since the container may predate the key.
    """
    timeout = request["timeout"]
    fetch = fetch or fetch_status

    def one(key):
        value = (environ.get(key["env"]) or "").strip()
        if not value:
            return key["env"], UNKNOWN
        spec = request["probes"][key["provider"]]
        status = fetch(spec["url"], headers(spec["auth"], value), timeout)
        return key["env"], verdict(status)

    keys = request["keys"]
    if not keys:
        return {}
    with ThreadPoolExecutor(max_workers=min(len(keys), 8)) as pool:
        return dict(pool.map(one, keys))


def main():
    """
    Returns:
        The process exit status.
    """
    print(json.dumps(probe(json.load(sys.stdin), os.environ), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
