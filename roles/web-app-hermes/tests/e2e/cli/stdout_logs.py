#!/usr/bin/env python3
"""Prove that a refused API request reaches the stdout of the Hermes container.

Env:
    HERMES_API_PORT: port of the API server inside the container.
    MCP_CLIENT_CONTAINER: addressable Hermes container.
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys
import time

PATH = "/v1/models"
ATTEMPTS = 15
TIMEOUT = 60


def verdict(log: str, canary: str, planted: list[str]) -> str:
    """Return why *log* does not hold the request of *canary* cleanly, or ``""``.

    Args:
        log: what the container printed.
        canary: the user agent the request was sent with.
        planted: the words of its query string, its Referer and its key.
    """
    line = (
        rf'^\S+ - \S+ \[[^\]]+\] "GET {PATH} HTTP/[\d.]+" 401 \d+ "[^"?]*" "{canary}"$'
    )
    count = len(re.findall(line, log, re.MULTILINE))
    if count != 1:
        return (
            f"the log holds {count} access lines of the test request {canary} to "
            f"{PATH} with the status 401 and no query string, want 1"
        )
    refused = rf"API server rejected invalid API key: .*user_agent='{canary}'"
    if not re.search(refused, log):
        return (
            "the log has no line 'API server rejected invalid API key' for the test "
            f"request {canary}"
        )
    if any(word in log for word in planted):
        return (
            "the log holds the query string, the Referer query or the API key of the "
            f"test request {canary}"
        )
    return ""


def container_log(container: str) -> str:
    """Return what *container* printed within the last two minutes."""
    done = subprocess.run(
        ["container", "logs", "--since", "2m", container],
        capture_output=True,
        text=True,
        check=False,
        timeout=TIMEOUT,
    )
    return done.stdout + done.stderr


def main() -> int:
    container = os.environ["MCP_CLIENT_CONTAINER"]
    port = os.environ["HERMES_API_PORT"]
    canary = f"canary-{secrets.token_hex(8)}"
    planted = [secrets.token_hex(16) for _ in range(3)]
    request = [
        *("curl", "-sS", "-o", "/dev/null", "--max-time", "30", "-A", canary),
        *("-e", f"http://example.org/?x={planted[0]}"),
        *("-H", f"Authorization: Bearer {planted[1]}"),
        f"http://127.0.0.1:{port}{PATH}?x={planted[2]}",
    ]
    subprocess.run(
        ["container", "exec", container, *request], check=True, timeout=TIMEOUT
    )
    for _ in range(ATTEMPTS):
        reason = verdict(container_log(container), canary, planted)
        if not reason:
            print("[OK] a refused request reaches stdout without its secrets")
            return 0
        time.sleep(1)
    print(f"[FAIL] {container}: {reason}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
