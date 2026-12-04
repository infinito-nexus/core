#!/usr/bin/env python3
"""Usage: onion_probe.py <domain>. Prints the last HTTP code; exits 0 on 200-499, 1 otherwise.

Env:
    TOR_SOCKS      SOCKS proxy for onion domains, host:port
    ONION_SUFFIX   host suffix of the tor network, from the network registry
    RETRIES        attempts per domain
    SLEEP_SECONDS  wait between attempts
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys
import time

_ANSWERED = re.compile(r"[234][0-9]{2}")
_NO_ANSWER = "000"
_MAX_TIME_SECONDS = "60"


def _required(name: str, hint: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"pass {name} as env ({hint})")
    return value


def curl_argv(domain: str, *, onion_suffix: str, socks: str) -> list[str]:
    """Exception: fresh random SOCKS credentials per onion attempt make Tor
    (IsolateSOCKSAuth) build a new circuit, so a retry never reuses a dead one.

    Args:
        domain: host to fetch ``/`` from.
        onion_suffix: host suffix that routes a domain through Tor.
        socks: SOCKS proxy for onion domains, host:port.

    Returns:
        The argv list, ready for subprocess without a shell.
    """
    proxy: list[str] = []
    scheme = "https"
    if domain.endswith(onion_suffix):
        scheme = "http"
        isolation = secrets.token_hex(8)
        proxy = ["--proxy", f"socks5h://{isolation}:{isolation}@{socks}"]
    return [
        "curl",
        *proxy,
        "--silent",
        "--show-error",
        "--location",
        "--insecure",
        "--max-time",
        _MAX_TIME_SECONDS,
        "-o",
        "/dev/null",
        "-w",
        "%{http_code}",
        f"{scheme}://{domain}/",
    ]


def probe(
    domain: str,
    *,
    onion_suffix: str,
    socks: str,
    retries: int,
    sleep_seconds: float,
    runner,
    sleeper,
) -> tuple[bool, str]:
    """Args:
        domain: host to probe.
        onion_suffix: host suffix that routes a domain through Tor.
        socks: SOCKS proxy for onion domains, host:port.
        retries: attempts before giving up.
        sleep_seconds: wait between attempts.
        runner: runs one argv and returns a CompletedProcess with text stdout.
        sleeper: waits the given seconds.

    Returns:
        Whether the domain answered, and the last HTTP code seen.
    """
    code = _NO_ANSWER
    for attempt in range(1, retries + 1):
        result = runner(
            curl_argv(domain, onion_suffix=onion_suffix, socks=socks),
            stdout=subprocess.PIPE,
            text=True,
            check=False,
        )
        code = result.stdout.strip() or _NO_ANSWER
        if _ANSWERED.fullmatch(code):
            return True, code
        if attempt < retries:
            sleeper(sleep_seconds)
    return False, code


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        raise SystemExit("usage: onion_probe.py <domain>")
    answered, code = probe(
        argv[0],
        onion_suffix=_required("ONION_SUFFIX", "the tor network suffix"),
        socks=_required("TOR_SOCKS", "host:port of the node SOCKS proxy"),
        retries=int(_required("RETRIES", "attempts per domain")),
        sleep_seconds=float(_required("SLEEP_SECONDS", "wait between attempts")),
        runner=subprocess.run,
        sleeper=time.sleep,
    )
    print(code)
    return 0 if answered else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
