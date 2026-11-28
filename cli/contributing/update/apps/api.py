from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from cli.contributing.update.apps.spec import GH_TIMEOUT_SECONDS

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    Gh = Callable[[Sequence[str], bytes | None], bytes]
    Ask = Callable[[str], str]
    Say = Callable[[str], None]


@dataclass
class Setup:
    gh: Gh
    repo: str
    slugs: dict[str, str]
    downloads: Path | None
    ask: Ask
    say: Say
    rotate: bool
    pems: list[Path] = field(default_factory=list)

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


def get(setup: Setup, path: str) -> Any:
    """
    Args:
        setup: the run's state.
        path: REST path below ``https://api.github.com/``.

    Returns:
        the decoded JSON body, or ``None`` when GitHub answers 404.
    """
    try:
        out = setup.gh(["api", path], None)
    except subprocess.CalledProcessError as exc:
        if b"HTTP 404" in (exc.stderr or b""):
            return None
        raise
    return json.loads(out) if out.strip() else None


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
