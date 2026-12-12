#!/usr/bin/env python3
"""Args:
    domain: the only positional argument, the vhost name to probe.

Returns:
    Prints the last HTTP code, followed by ``-> handover <host>`` when an onion
    vhost redirects out of the tor network; exit 0 on 200-499, 1 otherwise.

Env:
    TOR_SOCKS      SOCKS proxy for onion domains, host:port
    ONION_SUFFIX   host suffix of the tor network, from the network registry
    RETRIES        attempts per domain
    SLEEP_SECONDS  wait between attempts
"""

from __future__ import annotations

import os
import pathlib
import re
import secrets
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

_ANSWERED = re.compile(r"[234][0-9]{2}")
_REDIRECT = re.compile(r"3[0-9]{2}")
_NO_ANSWER = "000"
_MAX_TIME_SECONDS = "60"
_WILDCARD_PREFIX = "*."
_WILDCARD_LABEL = "probe"
_ONION_REDIRECT_HOPS = 10


def _required(name: str, hint: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"pass {name} as env ({hint})")
    return value


def isolated_proxy(socks: str) -> str:
    """Exception: fresh random SOCKS credentials per onion attempt make Tor
    (IsolateSOCKSAuth) build a new circuit, so a retry never reuses a dead one.

    Args:
        socks: SOCKS proxy for onion domains, host:port.

    Returns:
        A socks5h proxy URL with credentials no earlier attempt used.
    """
    isolation = secrets.token_hex(8)
    return f"socks5h://{isolation}:{isolation}@{socks}"


def curl_argv(
    url: str, *, proxy: str | None, follow: bool, cookie_jar: str
) -> list[str]:
    """Args:
        url: the URL to fetch.
        proxy: the proxy URL for an onion host, None to fetch directly.
        follow: whether curl follows redirects itself.
        cookie_jar: file curl reads the session cookies from and saves them to.

    Returns:
        The argv list, ready for subprocess without a shell; curl prints the
        HTTP code and the redirect target.
    """
    return [
        "curl",
        *(["--proxy", proxy] if proxy else []),
        "--silent",
        "--show-error",
        "--cookie",
        cookie_jar,
        "--cookie-jar",
        cookie_jar,
        *(["--location"] if follow else []),
        "--insecure",
        "--max-time",
        _MAX_TIME_SECONDS,
        "-o",
        "/dev/null",
        "-w",
        "%{http_code} %{redirect_url}",
        url,
    ]


def attempt(domain: str, *, onion_suffix: str, socks: str) -> tuple[bool, str]:
    """Exception: a wildcard vhost is probed through a concrete label and
    counts by its own answer, since its redirect may lead to a name Tor cannot
    resolve. An onion vhost follows redirects only while they stay on the tor
    network, because a handover vhost redirects to the clearnet site Tor
    cannot reach; that redirect is the vhost's answer. Every hop of one
    attempt shares a fresh cookie jar, as a browser does: an app that keeps
    its login state in the session (MediaWiki PluggableAuth autologin)
    redirects a cookie-less client in an endless loop.

    Args:
        domain: vhost name to probe; ``*.<rest>`` probes ``probe.<rest>``.
        onion_suffix: host suffix that routes a domain through Tor.
        socks: SOCKS proxy for onion domains, host:port.

    Returns:
        Whether the vhost answered with curl succeeding, and the HTTP code
        seen, with the handover target when the vhost left the tor network.
    """
    wildcard = domain.startswith(_WILDCARD_PREFIX)
    host = (
        f"{_WILDCARD_LABEL}.{domain[len(_WILDCARD_PREFIX) :]}" if wildcard else domain
    )
    onion = host.endswith(onion_suffix)
    proxy = isolated_proxy(socks) if onion else None
    hop_limit = _ONION_REDIRECT_HOPS if onion and not wildcard else 0
    url = f"{'http' if onion else 'https'}://{host}/"
    code = _NO_ANSWER
    with tempfile.TemporaryDirectory(prefix="onion-probe-") as session:
        cookie_jar = str(pathlib.Path(session) / "cookies")
        for _hop in range(hop_limit + 1):
            result = subprocess.run(
                curl_argv(
                    url,
                    proxy=proxy,
                    follow=not wildcard and not onion,
                    cookie_jar=cookie_jar,
                ),
                stdout=subprocess.PIPE,
                text=True,
                check=False,
            )
            code, _, target = result.stdout.strip().partition(" ")
            code = code or _NO_ANSWER
            if result.returncode != 0:
                return False, code
            if not hop_limit or not _REDIRECT.fullmatch(code) or not target:
                return bool(_ANSWERED.fullmatch(code)), code
            next_host = urlsplit(target).hostname or ""
            if not next_host.endswith(onion_suffix):
                return True, f"{code} -> handover {next_host}"
            url = target
    return False, code


def probe(
    domain: str,
    *,
    onion_suffix: str,
    socks: str,
    retries: int,
    sleep_seconds: float,
) -> tuple[bool, str]:
    """Args:
        domain: vhost name to probe.
        onion_suffix: host suffix that routes a domain through Tor.
        socks: SOCKS proxy for onion domains, host:port.
        retries: attempts before giving up.
        sleep_seconds: wait between attempts.

    Returns:
        Whether the domain answered, and the last HTTP code seen.
    """
    code = _NO_ANSWER
    for number in range(1, retries + 1):
        answered, code = attempt(domain, onion_suffix=onion_suffix, socks=socks)
        if answered:
            return True, code
        if number < retries:
            time.sleep(sleep_seconds)
    return False, code


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        raise SystemExit("usage: probe.py <domain>")
    answered, code = probe(
        argv[0],
        onion_suffix=_required("ONION_SUFFIX", "the tor network suffix"),
        socks=_required("TOR_SOCKS", "host:port of the node SOCKS proxy"),
        retries=int(_required("RETRIES", "attempts per domain")),
        sleep_seconds=float(_required("SLEEP_SECONDS", "wait between attempts")),
    )
    print(code)
    return 0 if answered else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
