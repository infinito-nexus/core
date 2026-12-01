from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from cli.contributing.update.apps.spec import (
    API_URL,
    GH_TIMEOUT_SECONDS,
    AppRequestError,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    Gh = Callable[[Sequence[str], bytes | None], bytes]
    Ask = Callable[[str], str]
    Say = Callable[[str], None]
    Http = Callable[[str, str, dict[str, str], bytes | None], tuple[int, bytes]]


@dataclass
class Setup:
    gh: Gh
    http: Http
    repo: str
    slugs: dict[str, str]
    downloads: Path | None
    ask: Ask
    say: Say
    rotate: bool
    pems: list[Path] = field(default_factory=list)
    proven: set[str] = field(default_factory=set)

    @property
    def org(self) -> str:
        return self.repo.split("/", maxsplit=1)[0]

    @property
    def name(self) -> str:
        return self.repo.split("/", maxsplit=1)[1]


def run_gh(args: Sequence[str], stdin: bytes | None) -> bytes:
    return subprocess.run(
        ["gh", *args],
        input=stdin,
        capture_output=True,
        check=True,
        timeout=GH_TIMEOUT_SECONDS,
    ).stdout


def run_http(
    method: str, url: str, headers: dict[str, str], body: bytes | None
) -> tuple[int, bytes]:
    """
    Args:
        method: the HTTP method.
        url: an ``https://api.github.com/`` URL.
        headers: the request headers, credentials included; never printed.
        body: the request body, ``None`` for none.

    Returns:
        the response status and body, also for an error status.

    Raises:
        AppRequestError: *url* leaves ``API_URL`` or GitHub answers with a
            redirect, which is never followed.
    """
    parts = urlsplit(url)
    allowed = urlsplit(API_URL)
    if (
        parts.scheme != allowed.scheme
        or parts.hostname != allowed.hostname
        or parts.port != allowed.port
        or parts.username is not None
        or parts.password is not None
        or not parts.path.startswith("/")
    ):
        raise AppRequestError(f"{method} refused: the URL leaves {API_URL}")
    request = urllib.request.Request(url, data=body, headers=headers, method=method)  # noqa: S310 - scheme, host and port checked against API_URL above
    opener = urllib.request.build_opener(RefuseRedirects)
    try:
        with opener.open(request, timeout=GH_TIMEOUT_SECONDS) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class RefuseRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        path = urlsplit(req.full_url).path
        raise AppRequestError(
            f"{req.get_method()} {path} answered HTTP {code}, a redirect; refused"
        )


def read(setup: Setup, args: Sequence[str]) -> bytes | None:
    try:
        return setup.gh(["api", *args], None)
    except subprocess.CalledProcessError as exc:
        if b"HTTP 404" in (exc.stderr or b""):
            return None
        raise


def get(setup: Setup, path: str) -> Any:
    """
    Args:
        setup: the run's state.
        path: REST path below ``https://api.github.com/``.

    Returns:
        the decoded JSON body, or ``None`` when GitHub answers 404.
    """
    out = read(setup, [path])
    return json.loads(out) if out and out.strip() else None


def items(setup: Setup, path: str, jq: str) -> list[Any] | None:
    """
    Args:
        setup: the run's state.
        path: REST path of a paginated list, query string included.
        jq: a filter emitting one JSON object per item.

    Returns:
        the objects across every page, or ``None`` when GitHub answers 404.
    """
    out = read(setup, [path, "--paginate", "--jq", jq])
    if out is None:
        return None
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def write(setup: Setup, method: str, path: str, *fields: str) -> None:
    setup.gh(["api", "--method", method, path, *fields], None)


def gh_failure(exc: subprocess.CalledProcessError) -> list[str]:
    """
    Args:
        exc: the failed ``gh`` call; keys travel on stdin, so its arguments
            hold no secret.

    Returns:
        the lines that tell the operator what failed and how to recover.
    """
    detail = (exc.stderr or b"").decode("utf-8", "replace").strip()
    command = " ".join(str(arg) for arg in exc.cmd)
    return [
        f"\n❌ {command} failed: {detail or f'exit code {exc.returncode}'}",
        "   Run 'gh auth status'; after 'gh auth login' run this command again.",
        "   Reading the organization's App installations needs an organization owner",
        "   and the 'read:org' scope: 'gh auth refresh -s read:org'.",
    ]


def epoch(stamp: str) -> float:
    return datetime.fromisoformat(stamp).timestamp()


def clock(seconds: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(seconds))
