#!/usr/bin/env python3
"""Interrogate the deployed package cache through its own containers.

Every assertion is made against the running stack: Nexus is asked for each
declared repository, the frontend is asked for the certificates it serves,
and each cached hostname is requested through the frontend exactly as a
package manager would. A declaration the deploy did not realise therefore
fails here rather than passing on the strength of the file that declared it.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import time
from datetime import datetime

NEXUS = os.environ["CACHE_PACKAGE_TEST_CONTAINER"]
FRONTEND = os.environ["CACHE_PACKAGE_TEST_FRONTEND"]
PORT = os.environ["CACHE_PACKAGE_TEST_PORT"]
CERTS_DIR = os.environ["CACHE_PACKAGE_TEST_CERTS_DIR"]
REPOS = json.loads(os.environ["CACHE_PACKAGE_TEST_REPOS"])
HOSTS = json.loads(os.environ["CACHE_PACKAGE_TEST_HOSTS"])
MARKER = os.environ["CACHE_PACKAGE_TEST_BACKEND_MARKER"]

NO_HEADER = "-"
NEXUS_IO_FAILURE = "502"
TIMEOUT = 60
LOG_WINDOW = "2m"
LOG_ATTEMPTS = 15
ACCESS_LINE = re.compile(
    r'^\S+ - \S+ \[[^\]]+\] "GET (?P<path>\S+) HTTP/[\d.]+" \d{3} .*$', re.MULTILINE
)
APPLICATION_LINE = re.compile(
    r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}[+-]\d{4} (?:INFO|WARN|ERROR) +\[[^\]]+\] "
    r"\S+ \S+ - (?!%PARSER_ERROR)\S",
    re.MULTILINE,
)

failures: list[str] = []


def run(container: str, argv: list[str]) -> tuple[int, str]:
    """Return the exit status and stdout of *argv* inside *container*.

    Args:
        container: the container to run in.
        argv: the command and its arguments.
    """
    done = subprocess.run(
        ["container", "exec", container, *argv],
        capture_output=True,
        text=True,
        check=False,
        timeout=TIMEOUT,
    )
    return done.returncode, done.stdout.strip()


def status(container: str, url: str, host: str = "") -> str:
    """Return the HTTP status *url* answers with, as seen from *container*."""
    argv = [
        "curl",
        "-sS",
        "-o",
        "/dev/null",
        "-w",
        "%{http_code}",
        "-k",
        "--max-time",
        "30",
    ]
    if host:
        argv += ["-H", f"Host: {host}"]
    code, out = run(container, [*argv, url])
    return out if code == 0 else ""


def response_head(container: str, url: str, host: str) -> str:
    """Return the response header block *url* answers with through *container*.

    Args:
        container: the container to send the request from.
        url: the URL to request.
        host: the Host header to send.
    """
    argv = [
        "curl",
        "-sS",
        "-o",
        "/dev/null",
        "-D",
        "-",
        "-k",
        "--max-time",
        "30",
        "-H",
        f"Host: {host}",
        url,
    ]
    _, out = run(container, argv)
    return out


def parse_head(head: str) -> tuple[str, dict[str, str]]:
    """Return the status code and headers of the last response in *head*.

    Args:
        head: what ``curl -D -`` printed, interim ``1xx`` responses first.

    Returns:
        The status code, empty when no status line arrived, and the headers
        keyed by their lower-cased name.
    """
    code, headers = "", {}
    for raw in head.splitlines():
        line = raw.strip()
        if line.startswith("HTTP/"):
            parts = line.split()
            code, headers = (parts[1] if len(parts) > 1 else ""), {}
        elif ":" in line:
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
    return code, headers


def nexus_answered(timing: str) -> bool:
    """Whether nginx parsed a response header from Nexus on its final attempt.

    Args:
        timing: nginx's ``$upstream_header_time`` as the marker carries it:
            one entry per attempt, ``,`` between peers and `` : `` across an
            internal redirect such as the mirror fallback, ``-`` for an
            attempt that got no header, empty when nginx never proxied.
    """
    last = re.split(r"[,:]", timing)[-1].strip()
    return last not in {"", NO_HEADER}


def proxied_verdict(target: str, repo: str, head: str, marker: str) -> str:
    """Return why *head* shows the cache cannot serve *repo*, or ``""``.

    Args:
        target: the host, path and port the request went to, for the message.
        repo: the repository the route proxies onto.
        head: the response header block from :func:`response_head`.
        marker: the header the frontend carries ``$upstream_header_time`` in.
    """
    code, headers = parse_head(head)
    timing = headers.get(marker.lower(), "")
    if not nexus_answered(timing):
        return (
            f"{target} answered {code!r} with {marker} {timing!r}, so nginx got "
            f"no response from Nexus; the frontend did not reach repository {repo}"
        )
    if code == NEXUS_IO_FAILURE:
        return (
            f"{target} answered {code!r} from Nexus: Nexus could not reach "
            f"upstream for repository {repo}, or could not store what it fetched"
        )
    return ""


def access_verdict(
    container: str, log: str, canary: str, planted: list[str], referer: str
) -> str:
    """Return why *log* lacks a clean access line for *canary*, or ``""``.

    Args:
        container: the container the log belongs to, for the message.
        log: what the container printed.
        canary: the last path segment of the request.
        planted: the words the request carried in its query and its Referer.
        referer: what the line prints of the Referer; empty for a container
            whose access log has no field for it.
    """
    lines = [
        match[0]
        for match in ACCESS_LINE.finditer(log)
        if match["path"].endswith(f"/{canary}")
    ]
    if len(lines) != 1:
        return (
            f"{container} printed {len(lines)} access lines whose path ends in "
            f"/{canary}, want one; none means its access log does not reach "
            "stdout or prints the query string"
        )
    if referer not in lines[0]:
        return f"{container} printed the access line of /{canary} without {referer}"
    leaked = [word for word in planted if word in log]
    if leaked:
        return (
            f"{container} printed {leaked}, part of the query string of the test "
            "request or of its Referer"
        )
    return ""


def sign_in_verdict(container: str, log: str, canary: str, password: str) -> str:
    """Return why *log* lacks the refused sign-in of *canary*, or ``""``.

    Args:
        container: the container the log belongs to, for the message.
        log: what the container printed.
        canary: the user agent the sign-in was sent with.
        password: the wrong password it was sent with.
    """
    records = [
        json.loads(line)
        for line in log.splitlines()
        if line.startswith('{"timestamp":')
    ]
    refused = [
        record["attributes"]
        for record in records
        if record.get("type") == "authentication"
        and record["attributes"].get("userAgent") == canary
        and record["attributes"].get("wasSuccessful") is False
    ]
    if len(refused) != 1:
        return (
            f"{container} printed {len(refused)} refused sign-ins for {canary}, "
            "want one; none means its audit log does not reach stdout"
        )
    if password in log:
        return f"{container} printed the password of a refused sign-in"
    return ""


def application_verdict(container: str, log: str) -> str:
    """Return why *log* lacks the lines Nexus writes about itself, or ``""``.

    Args:
        container: the container the log belongs to, for the message.
        log: what the container printed since its start.
    """
    if APPLICATION_LINE.search(log):
        return ""
    return (
        f"{container} printed no readable line of Nexus itself since its start, "
        "so the errors of Nexus are lost; a class its log configuration names "
        "may be gone from this version"
    )


def log_files_verdict(listed: str, started: int) -> str:
    """Return why the log files Nexus looks for are not there, or ``""``.

    Args:
        listed: one line per file with its time of change, its size and its name.
        started: when the container started. Older task logs come from an earlier
            start, because the folder outlives the container.
    """
    files = [line.split(" ", 2) for line in listed.splitlines()]
    if not any(name == "stdout.log" and size == "0" for _, size, name in files):
        state = "an empty stdout.log"
    elif not any(
        name.startswith("tasks/") and size != "0" and int(changed) >= started
        for changed, size, name in files
    ):
        state = "a task log with content since the start of the container"
    else:
        return ""
    return (
        f"expected {state} in $NEXUS_DATA/log; if Nexus runs, compare the "
        "appender names in files/logback.xml with this Nexus version"
    )


def container_log(container: str, since: str) -> str:
    """Return what *container* printed, as far as it can be read in time.

    Args:
        container: the container whose log to read.
        since: the start of the window, an age or a timestamp.
    """
    try:
        done = subprocess.run(
            ["container", "logs", "--since", since, container],
            capture_output=True,
            check=False,
            timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired as cut:
        done = cut
    return b"".join(filter(None, (done.stdout, done.stderr))).decode(errors="replace")


def settled(verdict, container: str, *terms) -> str:
    """Return the verdict on the log of *container* once it passes or time is up.

    Args:
        verdict: ``access_verdict`` or ``sign_in_verdict``.
        container: the container whose log to judge.
        terms: the remaining arguments of the verdict.
    """
    for _ in range(LOG_ATTEMPTS):
        if not verdict(container, container_log(container, LOG_WINDOW), *terms):
            return ""
        time.sleep(1)
    return verdict(container, container_log(container, LOG_WINDOW), *terms)


def check_requests_reach_the_logs() -> None:
    entry, route = next(
        (entry, route)
        for entry in HOSTS
        if entry["listen"]
        for route in entry["routes"]
        if not REPOS[route["repo"]]["mirror"]
    )
    listener = entry["listen"][0]
    scheme = "https" if listener.get("tls") else "http"
    canary = f"canary-{secrets.token_hex(8)}"
    planted = [secrets.token_hex(16), secrets.token_hex(16)]
    url = f"{scheme}://127.0.0.1:{listener['port']}{route['path']}{canary}"
    run(
        FRONTEND,
        [
            "curl",
            "-sS",
            "-o",
            "/dev/null",
            "-k",
            "--max-time",
            "30",
            "-H",
            f"Host: {entry['host']}",
            "-e",
            f"http://example.org/?x={planted[1]}",
            f"{url}?token={planted[0]}",
        ],
    )
    failures.extend(
        filter(
            None,
            (
                settled(access_verdict, container, canary, planted, referer)
                for container, referer in (
                    (FRONTEND, '"http://example.org/"'),
                    (NEXUS, ""),
                )
            ),
        )
    )


def check_a_refused_sign_in_reaches_the_log() -> None:
    canary = f"canary-{secrets.token_hex(8)}"
    password = secrets.token_hex(16)
    run(
        NEXUS,
        [
            "curl",
            "-sS",
            "-o",
            "/dev/null",
            "--max-time",
            "30",
            "-A",
            canary,
            "-u",
            f"admin:{password}",
            f"http://127.0.0.1:{PORT}/service/rest/v1/security/users",
        ],
    )
    verdict = settled(sign_in_verdict, NEXUS, canary, password)
    if verdict:
        failures.append(verdict)


def started_at(container: str) -> str:
    return subprocess.run(
        [
            "container",
            "inspect",
            "--type",
            "container",
            "--format",
            "{{.State.StartedAt}}",
            container,
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=TIMEOUT,
    ).stdout.strip()


def check_nexus_prints_its_own_lines() -> None:
    verdict = application_verdict(NEXUS, container_log(NEXUS, started_at(NEXUS)))
    if verdict:
        failures.append(verdict)


def check_nexus_finds_its_log_files() -> None:
    """Nexus takes its support ZIP and its task logs from appenders it knows by name."""
    _, listed = run(
        NEXUS,
        [
            "sh",
            "-c",
            'cd "$NEXUS_DATA/log" && stat -c "%Y %s %n" stdout.log tasks/*.log',
        ],
    )
    verdict = log_files_verdict(
        listed, int(datetime.fromisoformat(started_at(NEXUS)).timestamp())
    )
    if verdict:
        failures.append(verdict)


def check_nexus_is_up() -> None:
    code = status(NEXUS, f"http://127.0.0.1:{PORT}/service/rest/v1/status")
    if code != "200":
        failures.append(f"Nexus status endpoint answered {code!r}, want 200")


def check_every_declared_repository_exists() -> None:
    """Ask the registry which repositories Nexus holds."""
    code, body = run(
        NEXUS,
        [
            "curl",
            "-sS",
            "-k",
            "--max-time",
            "30",
            f"http://127.0.0.1:{PORT}/service/rest/v1/repositories",
        ],
    )
    if code != 0:
        failures.append("Nexus did not answer the repository registry")
        return

    held = {entry.get("name") for entry in json.loads(body)}
    failures.extend(
        f"repository {name} is declared but Nexus does not hold it; "
        "the bootstrap did not create it"
        for name in sorted(set(REPOS) - held)
    )


def check_frontend_serves_a_cert_per_tls_host() -> None:
    for entry in HOSTS:
        if not any(listener.get("tls") for listener in entry.get("listen", [])):
            continue
        host = entry["host"]
        for suffix in ("crt", "key"):
            code, _ = run(FRONTEND, ["test", "-s", f"{CERTS_DIR}/{host}.{suffix}"])
            if code != 0:
                failures.append(
                    f"{host} is served over TLS but {CERTS_DIR}/{host}.{suffix} "
                    "is missing or empty, so nginx cannot complete a handshake"
                )


def check_every_host_is_proxied() -> None:
    """Each cached hostname must reach its repository through the frontend."""
    for entry in HOSTS:
        host = entry["host"]
        for listener in entry.get("listen", []):
            scheme = "https" if listener.get("tls") else "http"
            port = listener.get("port")
            for route in entry.get("routes", []):
                url = f"{scheme}://127.0.0.1:{port}{route['path']}"
                verdict = proxied_verdict(
                    f"{host}{route['path']} on port {port}",
                    route["repo"],
                    response_head(FRONTEND, url, host),
                    MARKER,
                )
                if verdict:
                    failures.append(verdict)


def main() -> int:
    check_nexus_is_up()
    check_every_declared_repository_exists()
    check_frontend_serves_a_cert_per_tls_host()
    check_every_host_is_proxied()
    check_requests_reach_the_logs()
    check_a_refused_sign_in_reaches_the_log()
    check_nexus_prints_its_own_lines()
    check_nexus_finds_its_log_files()

    if failures:
        for line in failures:
            print(f"[FAIL] {line}", file=sys.stderr)
        return 1
    print(f"OK: {len(REPOS)} repositories and {len(HOSTS)} hosts served by the cache")
    return 0


if __name__ == "__main__":
    sys.exit(main())
