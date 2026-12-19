from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from cli.meta.ci.roles.runtime.logparse import ANSI_RE, RUNNER_TS_RE, SEGMENT_RE

BEFORE_RE = re.compile(r"^--- before(?:: (?P<path>.+?)(?: \((?P<aspect>[^)]*)\))?)?$")


@dataclass
class FileChange:
    removed: dict[str, list[int]] = field(default_factory=dict)
    added: dict[str, list[int]] = field(default_factory=dict)

    def record(self, sign: str, text: str, number: int) -> None:
        side = self.removed if sign == "-" else self.added
        side.setdefault(text, []).append(number)

    def cancel(self, translate=None) -> None:
        """Drop every removed line the file gains back.

        Args:
            translate: maps a removed line to the text it must come back as;
                None compares the lines as they are.
        """
        for text in list(self.removed):
            numbers = self.removed[text]
            target = translate(text) if translate else text
            back = self.added.get(target, [])
            pairs = min(len(numbers), len(back))
            if not pairs:
                continue
            del numbers[:pairs]
            del back[:pairs]
            if not numbers:
                del self.removed[text]
            if not back:
                del self.added[target]

    def remaining(self) -> list[tuple[str, str, int]]:
        """Returns: (sign, text, log line number) of every line still changed."""
        return sorted(
            [("-", text, n) for text, ns in self.removed.items() for n in ns]
            + [("+", text, n) for text, ns in self.added.items() for n in ns],
            key=lambda item: item[2],
        )


def clean(raw: str) -> str:
    return ANSI_RE.sub("", RUNNER_TS_RE.sub("", raw.rstrip("\r\n")))


def last_sync_pass(lines: list[str]) -> list[tuple[int, str]]:
    """Args:
        lines: the cleaned log.

    Returns:
        (1-based line number, text) of every line of the last ``PASS 1`` segment,
        or an empty list when the log has none.
    """
    starts = [
        index
        for index, text in enumerate(lines)
        if (match := SEGMENT_RE.search(text)) and match.group("pass") == "1"
    ]
    if not starts:
        return []
    start = starts[-1]
    end = next(
        (
            index
            for index in range(start + 1, len(lines))
            if SEGMENT_RE.search(lines[index])
        ),
        len(lines),
    )
    return [(index + 1, lines[index]) for index in range(start, end)]


def read_changes(log: str | Path) -> dict[str, FileChange] | None:
    """Args:
        log: deploy output holding Ansible's ``--diff`` blocks.

    Returns:
        the changed lines per rendered file of the last sync pass, or None when
        the log holds no sync pass.
    """
    with Path(log).open(encoding="utf-8", errors="replace") as handle:
        segment = last_sync_pass([clean(raw) for raw in handle])
    if not segment:
        return None
    changes: dict[str, FileChange] = {}
    path = None
    for number, text in segment:
        header = BEFORE_RE.match(text)
        if header:
            aspect = header["aspect"]
            path = header["path"] if aspect in (None, "content") else None
            continue
        if path is None or not text or text.startswith((" ", "+++ after", "@@", "\\")):
            continue
        if text[0] in "-+":
            changes.setdefault(path, FileChange()).record(text[0], text[1:], number)
        else:
            path = None
    return changes
