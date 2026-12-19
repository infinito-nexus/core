from __future__ import annotations

import re
import subprocess
from typing import TYPE_CHECKING

from cli.contributing.role.audit.findings import TOPIC, Finding
from utils.roles.custom import COMMUNITY_TOPIC, REPOSITORY_PREFIX

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

_GITHUB = re.compile(
    r"(?:https://github\.com/|git@github\.com:)(?P<slug>[A-Za-z0-9-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?",
    re.ASCII,
)
ADD_TOPIC = f"gh repo edit --add-topic {COMMUNITY_TOPIC}"


def origin_slug(root: Path) -> str | None:
    """
    Args:
        root: a git checkout.

    Returns:
        ``<owner>/<repo>`` of its ``origin`` remote on GitHub, else ``None``.
    """
    result = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        cwd=root,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    match = _GITHUB.fullmatch(result.stdout.strip()) if result.returncode == 0 else None
    return match["slug"] if match else None


def topic_findings(
    root: Path, slug: str | None, topics: Callable[[str], list[str]]
) -> list[Finding]:
    """
    Args:
        root: the audited repository.
        slug: ``<owner>/<repo>`` of its GitHub origin, ``None`` without one.
        topics: returns the GitHub topics of a repository by slug.

    Returns:
        One ``topic`` finding when an ``i8-role-*`` repository has no GitHub
        origin or lacks the topic that makes it discoverable as a community
        role.
    """
    if not root.name.startswith(REPOSITORY_PREFIX):
        return []
    if slug is None:
        return [
            Finding(
                TOPIC,
                f".: no GitHub origin; push the repository to GitHub and run `{ADD_TOPIC}`",
            )
        ]
    if COMMUNITY_TOPIC in topics(slug):
        return []
    return [
        Finding(
            TOPIC,
            f".: {slug} lacks the GitHub topic {COMMUNITY_TOPIC}; run `{ADD_TOPIC}`",
        )
    ]
