#!/usr/bin/env python3
"""Check that requests to Stalwart and its webmail show up in their container logs.

Env:
    STALWART_CONTAINER: the local Stalwart container, its requests run inside it.
    STALWART_JMAP_URL: the JMAP endpoint inside that container.
    STALWART_SMTP_URL: the SMTP endpoint inside that container.
    STALWART_WEBMAIL_CONTAINER: the local webmail container, its requests run inside it.
    STALWART_WEBMAIL_LOGIN_FORM: 'true' while the webmail shows its login form
        instead of handing over to Keycloak.
    STALWART_WEBMAIL_URL: the web endpoint inside that container.
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys
import time

CLIENT = "192.0.2.10"
REFERER = "http://example.org/linked"
TIMEOUT = 60
LOG_WINDOW = "10m"
LOG_ATTEMPTS = 20
ACCESS_LINE = re.compile(
    r'\[[^\]]+\] "[A-Z]+ (?P<path>\S+) HTTP/[0-9.]+" [0-9]{3} [0-9]+ '
    r'"(?P<referer>[^"]*)" "[^"]*" "(?P<client>[^"]*)"$'
)
LOGIN_TOKEN = re.compile(r'name="_token" value="([^"]+)"')
COOKIE = re.compile(r"^set-cookie: ([^;\r\n]+)", re.IGNORECASE | re.MULTILINE)


def env(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise SystemExit(f"missing {name}")
    return value


def run(action: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    """Run ``container <action> <arguments>``.

    Raises:
        OSError: it failed; the text holds its exit code and what it said.
    """
    done = subprocess.run(
        ["container", action, *arguments],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=TIMEOUT + 30,
        check=False,
    )
    if done.returncode != 0:
        raise OSError(
            f"container {action} exited {done.returncode}: {done.stderr.strip()}"
        )
    return done


def curl(container: str, url: str, *options: str) -> str:
    """Return what curl printed for *url* inside *container*.

    Args:
        container: the container to run curl in.
        url: the address as seen from inside it.
        options: further curl options.
    """
    command = ["curl", "-sS", "--max-time", str(TIMEOUT), *options, url]
    return run("exec", "-i", container, *command).stdout


def container_log(container: str) -> str:
    done = run("logs", "--since", LOG_WINDOW, container)
    return done.stdout + done.stderr


def leak_verdict(log: str, canary: str, planted: list[str]) -> str:
    if any(word in log for word in planted):
        return (
            "the log holds a query string, a Referer query or sign-in data of "
            f"the test request {canary}"
        )
    return ""


def event_verdict(
    log: str, event: str, canary: str, client: str, planted: list[str]
) -> str:
    """Return why *log* lacks one clean line of *event* on *canary*, or ``""``.

    Args:
        log: what the container printed.
        event: the words every line of that event holds.
        canary: the word only the probe's own request carried.
        client: the client address the line must name, ``""`` for any.
        planted: the words that must be nowhere in the log.
    """
    lines = [line for line in log.splitlines() if event in line and canary in line]
    if len(lines) != 1:
        return f"the log holds {len(lines)} lines with '{event}' and {canary}, want 1"
    if client not in lines[0]:
        return f"the '{event}' line on {canary} does not name the client {client}"
    return leak_verdict(log, canary, planted)


def access_verdict(
    log: str, canary: str, referer: str, client: str, planted: list[str]
) -> str:
    """Return why *log* lacks one clean access line for the path ``/<canary>``, or ``""``.

    Args:
        log: what the container printed.
        canary: the path of the request without its slash.
        referer: the Referer of the request without its query.
        client: the client address the proxy handed over.
        planted: the words the request carried in its query and its Referer.
    """
    found = [match for match in map(ACCESS_LINE.search, log.splitlines()) if match]
    named = [
        (match["referer"], match["client"])
        for match in found
        if match["path"] == f"/{canary}"
    ]
    if named != [(referer, client)]:
        return (
            f"the log holds {len(named)} access lines for /{canary}, want 1 with the "
            f"Referer {referer} and the client {client}; found {named}"
        )
    return leak_verdict(log, canary, planted)


def settled(container: str, verdict, *arguments) -> str:
    reason = ""
    for _ in range(LOG_ATTEMPTS):
        reason = verdict(container_log(container), *arguments)
        if not reason:
            return ""
        time.sleep(1)
    return f"{container}: {reason}"


def check_greeting() -> str:
    canary = f"greeting-{secrets.token_hex(8)}.invalid"
    curl(env("STALWART_CONTAINER"), f"{env('STALWART_SMTP_URL')}/{canary}")
    return settled(
        env("STALWART_CONTAINER"), event_verdict, "(smtp.ehlo)", canary, "", []
    )


def check_refused_sign_in() -> str:
    canary = f"sign-in-{secrets.token_hex(8)}.invalid"
    query, referer, password = (secrets.token_hex(16) for _ in range(3))
    curl(
        env("STALWART_CONTAINER"),
        f"{env('STALWART_JMAP_URL')}session?token={query}",
        "-u",
        f"nobody@{canary}:{password}",
        "-H",
        f"Forwarded: for={CLIENT}",
        "-e",
        f"{REFERER}?x={referer}",
    )
    return settled(
        env("STALWART_CONTAINER"),
        event_verdict,
        "(auth.failed)",
        canary,
        CLIENT,
        [query, referer, password],
    )


def check_webmail_request() -> str:
    canary = f".ht-{secrets.token_hex(8)}"
    query, referer = secrets.token_hex(16), secrets.token_hex(16)
    curl(
        env("STALWART_WEBMAIL_CONTAINER"),
        f"{env('STALWART_WEBMAIL_URL')}/{canary}?token={query}",
        "-H",
        f"X-Real-IP: {CLIENT}",
        "-e",
        f"{REFERER}?x={referer}",
    )
    return settled(
        env("STALWART_WEBMAIL_CONTAINER"),
        access_verdict,
        canary,
        REFERER,
        CLIENT,
        [query, referer],
    )


def check_webmail_sign_in() -> str:
    webmail, url = env("STALWART_WEBMAIL_CONTAINER"), env("STALWART_WEBMAIL_URL")
    canary = f"form-{secrets.token_hex(8)}.invalid"
    referer, password, user = (secrets.token_hex(16) for _ in range(3))
    page = curl(webmail, f"{url}/?_task=login", "-i")
    token = LOGIN_TOKEN.search(page)
    if not token:
        return f"{webmail}: the login form carries no request token"
    curl(
        webmail,
        f"{url}/?_task=login",
        "-u",
        f"{user}:{password}",
        "-H",
        f"X-Real-IP: {CLIENT}",
        "-e",
        f"{REFERER}?x={referer}",
        "-b",
        "; ".join(COOKIE.findall(page)),
        "--data-urlencode",
        f"_token={token[1]}",
        "--data-urlencode",
        "_task=login",
        "--data-urlencode",
        "_action=login",
        "--data-urlencode",
        f"_user=nobody@{canary}",
        "--data-urlencode",
        f"_pass={password}",
    )
    return settled(
        webmail,
        event_verdict,
        "IMAP Error: Login failed for",
        canary,
        CLIENT,
        [referer, password, user],
    )


def outcome(check) -> str:
    try:
        return check()
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"{check.__name__}: {error}"


def main() -> int:
    checks = [check_greeting, check_refused_sign_in, check_webmail_request]
    if env("STALWART_WEBMAIL_LOGIN_FORM") == "true":
        checks.append(check_webmail_sign_in)
    else:
        print("SKIP: the webmail hands its sign-in over to Keycloak")
    failures = [reason for reason in map(outcome, checks) if reason]
    for reason in failures:
        print(f"FAIL: {reason}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
