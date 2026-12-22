from __future__ import annotations

from typing import TYPE_CHECKING

from utils.roles.lifecycle_evidence.model import MET
from utils.roles.lifecycle_evidence.proposal import LADDER
from utils.roles.lifecycle_evidence.wave.apply import PROMOTE, direction

if TYPE_CHECKING:
    from utils.roles.lifecycle_evidence.model import Criterion
    from utils.roles.lifecycle_evidence.proposal import Verdict

HELD_LINES = 20


def link(target: str, repo: str) -> str:
    """Args:
        target: a URL, a repository path, or an inventory reference.
        repo: ``owner/repo`` the repository paths live in.

    Returns:
        The markdown for *target*: a URL as is, a ``roles/`` path as a link
        into ``main``, anything else as code.
    """
    if target.startswith(("https://", "http://")):
        return f"<{target}>"
    if target.startswith("roles/"):
        return f"[{target}](https://github.com/{repo}/blob/main/{target})"
    return f"`{target}`"


def _criterion(criterion: Criterion, repo: str) -> list[str]:
    lines = [f"- `{criterion.status}` **{criterion.name}**: {criterion.detail}"]
    lines.extend(f"  - {link(target, repo)}" for target in criterion.links)
    return lines


def evidence(verdict: Verdict) -> list[Criterion]:
    """Args:
        verdict: a verdict that moves its role.

    Returns:
        Every criterion of every stage up to the reached one for a promotion,
        so the CI jobs and specs behind it are linked too; every unmet
        criterion of the stages above the target for a demotion.
    """
    split = LADDER.index(str(verdict.proposed)) + 1
    if direction(verdict) == PROMOTE:
        reached = LADDER[:split]
        return [c for stage in reached for c in verdict.stages[stage]]
    lost = LADDER[split:]
    return [
        c
        for stage in lost
        if stage in verdict.stages
        for c in verdict.stages[stage]
        if c.status != MET
    ]


def _section(title: str, verdicts: list[Verdict], repo: str) -> list[str]:
    if not verdicts:
        return []
    lines = [f"## {title}", ""]
    for verdict in verdicts:
        lines.append(f"### {verdict.role}: {verdict.current} to {verdict.proposed}")
        lines.append("")
        for criterion in evidence(verdict):
            lines.extend(_criterion(criterion, repo))
        lines.append("")
    return lines


def render_body(
    applied: list[Verdict],
    held: list[tuple[Verdict, str]],
    runs: int,
    repo: str,
) -> str:
    """Args:
        applied: the changes the wave commits.
        held: the changes a lifecycle rule took back, with its output.
        runs: the N the CI criteria counted.
        repo: ``owner/repo`` the repository paths live in.

    Returns:
        The pull request body: one section per direction with each role's
        evidence links, then the held-back changes.
    """
    intro = (
        "Lifecycle wave proposed by `infinito meta roles lifecycle evidence` "
        f"from the last {runs} runs on upstream `main` that deployed each role. "
        "Each role is its own commit; a maintainer merges the wave, see "
        "[lifecycle.md](https://github.com/"
        f"{repo}/blob/main/docs/contributing/design/role/services/lifecycle.md)."
    )
    lines = [intro, ""]
    lines += _section(
        "Promotions", [v for v in applied if direction(v) == PROMOTE], repo
    )
    lines += _section(
        "Demotions", [v for v in applied if direction(v) != PROMOTE], repo
    )
    if held:
        lines += ["## Held back by lifecycle-reference or eol-dependency", ""]
        for verdict, failure in held:
            tail = "\n".join(failure.strip().splitlines()[-HELD_LINES:])
            lines += [
                f"### {verdict.role}: {verdict.current} to {verdict.proposed}",
                "",
                "```text",
                tail,
                "```",
                "",
            ]
    return "\n".join(lines).rstrip() + "\n"
