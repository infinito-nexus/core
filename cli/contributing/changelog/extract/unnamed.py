"""Version jumps between two releases that the changelog does not name."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple

from cli.contributing.changelog.archive.changelog_md import split_into_entries
from cli.contributing.changelog.archive.versioning import unpad_version
from cli.contributing.changelog.extract import git
from cli.contributing.changelog.extract.jumps import core, shown
from utils.cache.files import read_text
from utils.github.variant.baseline import RELEASE_TAG, all_release_tags, tag_key

if TYPE_CHECKING:
    from pathlib import Path

    from cli.contributing.changelog.extract.jumps import Jump

CHANGELOG = "CHANGELOG.md"
ARCHIVE = "docs/changelog"
_ARCHIVED = re.compile(r"^(\d{3}\.\d{3}\.\d{3})-\d{4}-\d\d-\d\d\.md$")


class Release(NamedTuple):
    """One release and what the changelog says about it.

    Args:
        version: The version of its entry.
        base: The release tag before it.
        head: The tag of the release, the staged tree as long as it has none.
        text: Its entry, together with those of earlier versions without a tag.
    """

    version: str
    base: str
    head: str
    text: str


def entries(repo: Path) -> dict[str, str]:
    """Return the text of every entry by version, oldest first.

    Args:
        repo: The repository.
    """
    found = {
        unpad_version(match[1]): read_text(str(path))
        for path in sorted((repo / ARCHIVE).glob("*.md"))
        if (match := _ARCHIVED.match(path.name))
    }
    inline, _ = split_into_entries(read_text(str(repo / CHANGELOG)))
    return found | {version: body for version, _, body in reversed(inline)}


def releases(repo: Path, texts: dict[str, str]) -> list[Release]:
    """Return every release that can be compared with the one before it.

    Args:
        repo: The repository.
        texts: The entries, as ``entries`` returns them.
    """
    tags = all_release_tags(repo)
    newest = list(texts)[-1]
    found, waiting = [], []
    for version, text in texts.items():
        waiting.append(text)
        tag = f"v{version}"
        if tag not in tags and (version != newest or not RELEASE_TAG.match(tag)):
            continue
        earlier = [known for known in tags if tag_key(known) < tag_key(tag)]
        if earlier:
            head = tag if tag in tags else git.run(repo, "write-tree").strip()
            base = max(earlier, key=tag_key)
            found.append(Release(version, base, head, "\n".join(waiting)))
        waiting = []
    return found


def _names(line: str, jump: Jump) -> bool:
    """Args:
    line: One line of an entry.
    jump: The jump it may name.
    """
    owner = jump.name.split(" ")[0] if jump.source[0].isupper() else jump.source
    old, new = (core(version) for version in shown(jump.old, jump.new))
    version = jump.new if old == new else new.removeprefix("commit ").removeprefix("v")
    return bool(
        re.search(rf"(?<![\w-]){re.escape(owner)}(?![\w-])", line)
        and re.search(rf"(?<![\d.]){re.escape(version)}(?!\.?\d)", line)
    )


def unnamed(jumps: list[Jump], text: str) -> list[Jump]:
    """Return the jumps of an existing pin that no line of the text names.

    Args:
        jumps: The jumps, as ``jumps.extract`` returns them.
        text: The changelog text of the release.
    """
    rows = text.splitlines()
    return [
        jump
        for jump in jumps
        if jump.old is not None and not any(_names(row, jump) for row in rows)
    ]
