"""Try a wrong password and hostile requests on the deployed WordPress, then judge the lines they leave.

Args:
    send URL HOST ACCOUNT RUN: send the requests for the domain HOST to the
        Apache at URL, with ACCOUNT as the account of the wrong password.
    check ACCOUNT RUN: read the log from stdin, print a verdict per
        expectation and never a log line, exit 1 when a line is missing or a
        secret is there.
    RUN: UUID the address of the visitor, the paths and the secrets derive
        from, so no line of anybody else counts.
"""

from __future__ import annotations

import json
import re
import sys
from http.client import HTTPConnection
from typing import TYPE_CHECKING, NamedTuple
from urllib.parse import urlencode, urlsplit
from uuid import UUID

if TYPE_CHECKING:
    from collections.abc import Iterable

ANSWER_SECONDS = 60
DOCKER_LINE_BYTES = 16384
FORGED_LINE = "%0A192.0.2.66%20-%20-%20forged"
HOSTILE_BROWSER = b'probe" 200 "' + b"\xff" * 8000
LONGEST_FILE_NAME = 4096
STATIC_FILE = "/wp-includes/css/dashicons.min.css"


class Visit(NamedTuple):
    """One request of the visitor.

    Args:
        method: method of the request.
        path: path as the visitor sends it.
        browser: name the browser gives itself.
        form: fields it posts.
    """

    method: str
    path: str
    browser: bytes = b"probe"
    form: dict[str, str] | None = None


def visitor(run: str) -> str:
    """Args:
        run: RUN.

    Returns:
        The documentation address the front proxy would name for this visitor.
    """
    digits = UUID(run).hex
    return f"2001:db8::{digits[:4]}:{digits[4:8]}:{digits[8:12]}"


def secrets(run: str) -> dict[str, str]:
    """Args:
        run: RUN.

    Returns:
        What must not reach the log, by the place that carries it.
    """
    return {place: f"{place}-{run}" for place in ("query", "referer", "password")}


def visits(account: str, run: str) -> list[Visit]:
    """Args:
        account: ACCOUNT.
        run: RUN.

    Returns:
        The requests of the visitor, in the order they are sent.
    """
    signin = {
        "log": account,
        "pwd": secrets(run)["password"],
        "wp-submit": "Log In",
    }
    return [
        Visit("GET", f"/{run}", HOSTILE_BROWSER),
        Visit("GET", f"/{run}{FORGED_LINE}"),
        Visit("GET", f"/{run}".ljust(LONGEST_FILE_NAME + 1, "a")),
        Visit("GET", f"/.ht-{run}"),
        Visit("FOO", STATIC_FILE),
        Visit("POST", "/wp-login.php", form=signin),
    ]


def send(url: str, host: str, account: str, run: str) -> None:
    """Send every request of the visitor.

    Args:
        url: URL.
        host: HOST.
        account: ACCOUNT.
        run: RUN.
    """
    address = urlsplit(url)
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Host": host,
        "Referer": f"https://{host}/?token={secrets(run)['referer']}",
        "X-Forwarded-Proto": "https",
        "X-Real-IP": visitor(run),
    }
    for visit in visits(account, run):
        connection = HTTPConnection(
            address.hostname, address.port, timeout=ANSWER_SECONDS
        )
        connection.request(
            visit.method,
            f"{visit.path}?api_key={secrets(run)['query']}",
            urlencode(visit.form) if visit.form else None,
            headers | {"User-Agent": visit.browser},
        )
        print(f"{visit.method} answered {connection.getresponse().status}")
        connection.close()


def expected(account: str, run: str) -> dict[str, re.Pattern[str]]:
    """Args:
        account: ACCOUNT.
        run: RUN.

    Returns:
        The whole line each request has to leave, by what that line proves.
    """
    address = re.escape(visitor(run))

    def access(request: str, browser: str) -> re.Pattern[str]:
        return re.compile(
            rf'{address} - - \[[^]]+\] "{re.escape(request)} HTTP/1\.1" \d{{3}} \d+ "-" "{browser}"'
        )

    signin = {
        "event": "signin_failed",
        "user": account,
        "srcip": visitor(run),
    }
    return {
        "a wrong password names the account and the visitor": re.compile(
            re.escape(json.dumps(signin, separators=(",", ":")))
        ),
        "a browser name cannot end its field or fill the line": access(
            f"GET /{run}", r'probe\\" 200 \\"(?:\\xff)+'
        ),
        "a line break in a path stays inside the line": access(
            f"GET /{run}{FORGED_LINE}", "probe"
        ),
        "a refused file leaves its path and status": access(f"GET /.ht-{run}", "probe"),
        "an error names the visitor": re.compile(
            rf"\[[^]]+\] \[[^]]+:error\] \[pid \d+\] .*\[client {address}\] AH\d+: .*/\.ht-{run}"
        ),
        "an unknown method leaves its path": access(f"FOO {STATIC_FILE}", "probe"),
    }


def missing(log: list[str], account: str, run: str) -> list[str]:
    """Args:
        log: the lines of the container.
        account: ACCOUNT.
        run: RUN.

    Returns:
        What no line proves that Docker keeps in one piece.
    """
    whole = [line for line in log if len(line.encode()) < DOCKER_LINE_BYTES]
    return [
        what
        for what, line in expected(account, run).items()
        if not any(map(line.fullmatch, whole))
    ]


def leaked(log: list[str], run: str) -> list[str]:
    """Args:
        log: the lines of the container.
        run: RUN.

    Returns:
        The places whose secret reached the log.
    """
    text = "\n".join(log)
    return [place for place, secret in secrets(run).items() if secret in text]


def verdict(lines: Iterable[str], account: str, run: str) -> tuple[bool, list[str]]:
    """Args:
        lines: the log of the container.
        account: ACCOUNT.
        run: RUN.

    Returns:
        Whether the log is as it should be, and the lines ``check`` prints.
    """
    log = [line.rstrip("\n") for line in lines]
    absent, open_to_read = missing(log, account, run), leaked(log, run)
    proven = [what for what in expected(account, run) if what not in absent]
    return not absent and not open_to_read, [
        *(f"MISSING in {len(log)} lines: {what}" for what in absent),
        *(f"LEAKED: the {place} secret" for place in open_to_read),
        *(f"OK: {what}" for what in proven),
    ]


def main(arguments: list[str]) -> int:
    """Args:
        arguments: ``send`` or ``check`` with its arguments, see above.

    Returns:
        The exit code.
    """
    match arguments:
        case ["send", url, host, account, run]:
            send(url, host, account, run)
            return 0
        case ["check", account, run]:
            sys.stdin.reconfigure(errors="backslashreplace")
            good, report = verdict(sys.stdin, account, run)
            print("\n".join(report))
            return 0 if good else 1
        case _:
            print(__doc__, file=sys.stderr)
            return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
