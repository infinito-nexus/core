from __future__ import annotations

from typing import TYPE_CHECKING

from utils.roles.lifecycle_evidence.model import FAILED, MET, Criterion

if TYPE_CHECKING:
    from utils.roles.lifecycle_evidence.model import Release

HOTFIX_LABEL = "🚑 hotfix"
OWN_TREES = ("tasks", "templates", "files")


def hotfix_reason(labels: list[str]) -> str | None:
    """
    Args:
        labels: the labels of the pull request that brought a commit.

    Returns:
        Why the commit counts as a hotfix, ``None`` when it does not: only the
        :data:`HOTFIX_LABEL` label marks one, the head branch name never does.
    """
    if HOTFIX_LABEL in labels:
        return f"label {HOTFIX_LABEL}"
    return None


def release_criterion(release: Release) -> Criterion:
    """Args:
        release: the role's release history.

    Returns:
        The ``release`` criterion: met when a tag holds the role and no later
        commit to its ``tasks/``, ``templates/`` or ``files/`` is a hotfix.
    """
    if release.tag is None:
        return Criterion("release", FAILED, "in no tagged release yet", ())
    if release.hotfixes:
        reasons = ", ".join(f"{h.sha[:12]} ({h.reason})" for h in release.hotfixes)
        return Criterion(
            "release",
            FAILED,
            f"hotfixed after {release.tag}: {reasons}",
            tuple(h.url for h in release.hotfixes),
        )
    return Criterion(
        "release",
        MET,
        f"shipped in {release.tag} without a later hotfix to {', '.join(OWN_TREES)}",
        (release.url,),
    )
