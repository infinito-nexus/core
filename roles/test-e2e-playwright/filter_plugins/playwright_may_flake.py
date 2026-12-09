from __future__ import annotations

import re

ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
FAILED_SUMMARY = re.compile(r"^\s*\d+ failed\s*\n((?:    \S.*(?:\n|$))*)", re.MULTILINE)
FAILURE_HEADER = re.compile(r"^  \d+\) \S.*$", re.MULTILINE)
LOCATION = re.compile(r"\S+?:\d+:\d+")
RETRY_HEADER = re.compile(r"^\s*Retry #\d+\b.*$", re.MULTILINE)
VALUE_MATCHER = re.compile(
    r"^\s*(?:Error: )?expect\(received\)\.(?:not\.)?\w+\(", re.MULTILINE
)
EXPECTED_LINE = re.compile(r"^\s*Expected:.*$", re.MULTILINE)
TRANSIENT_MARK = re.compile(
    r"timeout|timed out|net::|NS_ERROR_|ECONN|ETIMEDOUT|ENOTFOUND|EAI_AGAIN"
    r"|EHOSTUNREACH|ENETUNREACH|EPIPE|socket|proxy|socks|tor-transport|crash"
    r"|has been closed|exited unexpectedly|hang up|fetch failed"
    r"|NS_BINDING_ABORTED|Load request cancelled|context was destroyed"
    r"|Connection refused|Could not resolve host|failure in name resolution"
    r"|UNREACHABLE!|Bad Gateway|Service Unavailable|reset by peer"
    r"|^\s*Received:\s+\"?5\d\d\b|^\s*Received string:.*\b5\d\d\b"
    r"|^\s*Received:\s+false\s*$",
    re.IGNORECASE | re.MULTILINE,
)


def playwright_may_flake(output: str | None) -> bool:
    """Args:
        output: the run's stdout, as the list reporter printed it.

    Returns:
        False only when every attempt of every failed test stopped on a
        value matcher and no failure text outside ``Expected:`` lines names a
        timeout, transport error, 5xx or bare ``false``; True otherwise,
        also for an empty or cut output or one without numbered failures.
        A flaky test, listed with the failures but not under ``N failed``,
        decides nothing.
    """
    text = ANSI_ESCAPE.sub("", output or "")
    summary = FAILED_SUMMARY.search(text)
    if not summary:
        return True
    failed = set(LOCATION.findall(summary.group(1)))
    listing = text[: summary.start()]
    tests = [
        body
        for header, body in zip(
            FAILURE_HEADER.findall(listing),
            FAILURE_HEADER.split(listing)[1:],
            strict=True,
        )
        if LOCATION.search(header) and LOCATION.search(header).group(0) in failed
    ]
    attempts = [attempt for test in tests for attempt in RETRY_HEADER.split(test)]
    if not attempts or not all(VALUE_MATCHER.search(a) for a in attempts):
        return True
    return bool(TRANSIENT_MARK.search(EXPECTED_LINE.sub("", "".join(tests))))


class FilterModule:
    def filters(self) -> dict:
        return {"playwright_may_flake": playwright_may_flake}
