from __future__ import annotations

import re
from typing import TYPE_CHECKING

from utils.roles.entity.name import entity_name
from utils.roles.lifecycle_evidence.proposal import LADDER
from utils.roles.mapping import ROLE_FILE_META_SERVICES

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from utils.roles.lifecycle_evidence.proposal import Verdict

PROMOTE = "promote"
DEMOTE = "demote"


class WaveError(ValueError):
    pass


def _block(lines: list[str], key: str) -> tuple[int, int]:
    head = re.compile(rf"^{re.escape(key)}:\s*(#.*)?$")
    start = next((i for i, line in enumerate(lines) if head.match(line)), None)
    if start is None:
        raise WaveError(f"no top-level entry '{key}'")
    end = start + 1
    while end < len(lines) and (
        not lines[end].strip() or lines[end].startswith((" ", "\t", "#"))
    ):
        end += 1
    return start, end


def rewrite_lifecycle(text: str, entity: str, old: str, new: str) -> str:
    """Args:
        text: the body of a ``meta/services.yml``.
        entity: the role's primary entity key.
        old: the stage the entity carries now.
        new: the stage to write.

    Returns:
        The body with the entity's ``lifecycle`` (scalar or ``stage:`` form)
        moved from *old* to *new*, every other byte unchanged.

    Raises:
        WaveError: the entity or its ``lifecycle: <old>`` is not there.
    """
    lines = text.splitlines(keepends=True)
    start, end = _block(lines, entity)
    scalar = re.compile(rf"^(\s+lifecycle:\s*){re.escape(old)}(\s*(#.*)?\n?)$")
    stage = re.compile(rf"^(\s+stage:\s*){re.escape(old)}(\s*(#.*)?\n?)$")
    for index in range(start + 1, end):
        target, match = index, scalar.match(lines[index])
        if match is None and lines[index].strip() == "lifecycle:":
            target, match = _first(lines, index + 1, end, stage)
        if match is not None:
            lines[target] = f"{match.group(1)}{new}{match.group(2)}"
            return "".join(lines)
    raise WaveError(f"'{entity}' carries no 'lifecycle: {old}'")


def _first(
    lines: list[str], first: int, end: int, pattern: re.Pattern[str]
) -> tuple[int, re.Match[str] | None]:
    for index in range(first, end):
        match = pattern.match(lines[index])
        if match is not None:
            return index, match
    return first, None


def services_file(roles_dir: Path, role: str) -> Path:
    """Args:
        roles_dir: the directory holding every role.
        role: the role id.

    Returns:
        The role's ``meta/services.yml``.
    """
    return roles_dir / role / ROLE_FILE_META_SERVICES


def write_stage(roles_dir: Path, verdict: Verdict, stage: str, old: str) -> None:
    """
    Args:
        roles_dir: the directory holding every role.
        verdict: the role's verdict.
        stage: the stage to write.
        old: the stage the file carries now.
    """
    path = services_file(roles_dir, verdict.role)
    entity = entity_name(verdict.role) or verdict.role
    with path.open(encoding="utf-8") as handle:
        text = handle.read()
    path.write_text(rewrite_lifecycle(text, entity, old, stage), encoding="utf-8")


def direction(verdict: Verdict) -> str:
    """Args:
        verdict: a verdict that moves its role.

    Returns:
        :data:`PROMOTE` or :data:`DEMOTE`.
    """
    up = LADDER.index(str(verdict.proposed)) > LADDER.index(verdict.current)
    return PROMOTE if up else DEMOTE


def commit_message(verdict: Verdict) -> str:
    """Args:
        verdict: a verdict that moves its role.

    Returns:
        The Conventional Commits subject of the role's own commit.
    """
    return (
        f"chore({verdict.role}): {direction(verdict)} lifecycle "
        f"{verdict.current} to {verdict.proposed}"
    )


def apply_wave(
    roles_dir: Path, changes: list[Verdict], guard: Callable[[], str]
) -> tuple[list[Verdict], list[tuple[Verdict, str]]]:
    """Args:
        roles_dir: the directory holding every role.
        changes: the verdicts that move their role.
        guard: runs the ``lifecycle-reference`` and ``eol-dependency`` rules
            against the tree and returns their failure output, ``""`` when
            both pass.

    Returns:
        ``(applied, held)``: the changes left written, and every change taken
        back because a rule failed with it, with that rule's output.
    """
    for verdict in changes:
        write_stage(roles_dir, verdict, str(verdict.proposed), verdict.current)
    if not changes or not guard():
        return list(changes), []
    for verdict in changes:
        write_stage(roles_dir, verdict, verdict.current, str(verdict.proposed))
    applied: list[Verdict] = []
    held: list[tuple[Verdict, str]] = []
    for verdict in changes:
        write_stage(roles_dir, verdict, str(verdict.proposed), verdict.current)
        failure = guard()
        if failure:
            write_stage(roles_dir, verdict, verdict.current, str(verdict.proposed))
            held.append((verdict, failure))
        else:
            applied.append(verdict)
    return applied, held
