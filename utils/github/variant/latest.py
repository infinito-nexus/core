from __future__ import annotations

from typing import TYPE_CHECKING

from utils.github.variant.baseline import (
    Baseline,
    baseline_in,
    baseline_of,
    candidate_tags,
    tag_key,
    tags_carrying,
)
from utils.github.variant.markers import broken_baselines
from utils.roles.mapping import ROLE_FILE_META_MAIN

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence


def newest(
    tags: Sequence[str], broken: Mapping[str, str]
) -> tuple[str, tuple[tuple[str, str], ...]]:
    """Args:
    tags: the candidate release tags, in any order.
    broken: reason per release tag whose own deploy of the role fails.

    Returns:
        the newest usable tag, empty without one, and the broken tags
        skipped on the way to it.
    """
    skipped: list[tuple[str, str]] = []
    for tag in sorted(tags, key=tag_key, reverse=True):
        if tag not in broken:
            return tag, tuple(skipped)
        skipped.append((tag, broken[tag]))
    return "", tuple(skipped)


def latest_baseline_of(
    role: str, mode: str, architecture: str | None = None, variant: str = ""
) -> Baseline:
    """Args:
    role, mode, architecture, variant: see
        :func:`utils.github.variant.baseline.candidate_tags`.

    Returns:
        the newest release that can deploy the row, whether or not one of
        its dependencies changed since.
    """
    tags = candidate_tags(role, mode, architecture, variant)
    carried = tags_carrying(f"roles/{role}/{ROLE_FILE_META_MAIN}", tags)
    tag, skipped = newest(carried, broken_baselines(role))
    if not tag:
        return Baseline(role, "", (), skipped)
    return baseline_in(role, (tag,))._replace(tag=tag, skipped=skipped)


def baselines_for(
    migration_mode: str,
) -> Callable[[str, str, str | None, str], Baseline]:
    """Returns:
    the baseline lookup of the run's migration axis.
    """
    return latest_baseline_of if migration_mode == "latest" else baseline_of


def baseline_tag(
    role: str,
    mode: str,
    architecture: str | None = None,
    variant: str = "",
    *,
    migration_mode: str,
) -> str:
    return baselines_for(migration_mode)(role, mode, architecture, variant).tag
