from __future__ import annotations

from typing import TYPE_CHECKING

from utils.roles.lifecycle_evidence.model import MET, MISSING, Criterion

if TYPE_CHECKING:
    from utils.roles.lifecycle_evidence.model import Approval, PullRequest

MAINTAINER_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})


def external(approval: Approval, author: str, agents: frozenset[str]) -> bool:
    """Args:
        approval: one approving review.
        author: the pull request's author.
        agents: logins of agent accounts.

    Returns:
        Whether a maintainer gave it who is neither the author nor an agent
        account (a listed login or a GitHub bot).
    """
    return (
        approval.association in MAINTAINER_ASSOCIATIONS
        and approval.login != author
        and not approval.bot
        and approval.login not in agents
    )


def review_criterion(pulls: list[PullRequest], agents: frozenset[str]) -> Criterion:
    """Args:
        pulls: merged pull requests touching the role, newest first.
        agents: logins of agent accounts.

    Returns:
        The ``review`` criterion: met by the newest merged pull request that
        carries an external maintainer approval, missing when none of the
        pulls read does.
    """
    for pull in pulls:
        reviewers = [
            a.login for a in pull.approvals if external(a, pull.author, agents)
        ]
        if reviewers:
            return Criterion(
                "review",
                MET,
                f"#{pull.number} by {pull.author} approved by {', '.join(reviewers)}",
                (pull.url,),
            )
    return Criterion(
        "review",
        MISSING,
        f"none of {len(pulls)} merged pull requests read carries an approval "
        "from a maintainer who is neither its author nor an agent account",
        tuple(p.url for p in pulls),
    )
