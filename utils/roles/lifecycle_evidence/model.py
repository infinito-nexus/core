from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from pathlib import Path

MET = "met"
MISSING = "missing"
FAILED = "failed"

WEB = "web"
BACKEND = "backend"
WEB_PREFIXES = ("web-app-", "web-svc-")


def role_kind(role: str) -> str:
    """
    Args:
        role: the role id.

    Returns:
        :data:`WEB` for a role with a browser surface (``web-app-*`` and
        ``web-svc-*``), :data:`BACKEND` for every other role.
    """
    return WEB if role.startswith(WEB_PREFIXES) else BACKEND


def role_file(role_dir: Path, relative: str) -> str:
    """Args:
        role_dir: the role directory.
        relative: a path inside the role.

    Returns:
        The path from the repository root, as a pull request body links it.
    """
    return f"roles/{role_dir.name}/{relative}"


@dataclass(frozen=True)
class Criterion:
    """
    Attributes:
        name: the criterion, e.g. ``full_cycle``.
        status: :data:`MET`, :data:`FAILED` when the evidence contradicts the
            criterion, or :data:`MISSING` when the window the source reads
            holds too little data to decide.
        detail: the evidence found or the piece that is missing.
        links: URLs or repository paths that back the detail.
    """

    name: str
    status: str
    detail: str
    links: tuple[str, ...]


@dataclass(frozen=True)
class Outcome:
    """
    Attributes:
        state: the dedicated job's effective conclusion, e.g. ``success``.
        url: the job's URL.
    """

    state: str
    url: str


@dataclass(frozen=True)
class CiRun:
    """
    Attributes:
        url: the workflow run's URL.
        outcomes: role id to the outcome of its dedicated deploy job.
    """

    url: str
    outcomes: dict[str, Outcome]


@dataclass(frozen=True)
class Hotfix:
    """
    Attributes:
        sha: the commit that changed the role's own tree.
        url: where the commit or its pull request lives.
        reason: why it counts as a hotfix (the pull request's label).
    """

    sha: str
    url: str
    reason: str


@dataclass(frozen=True)
class Release:
    """
    Attributes:
        tag: the newest tag whose tree holds the role, ``None`` when none does.
        url: the tag's URL, ``""`` without a tag.
        hotfixes: hotfix commits to the role's tree after that tag.
    """

    tag: str | None
    url: str
    hotfixes: tuple[Hotfix, ...]


@dataclass(frozen=True)
class Approval:
    """
    Attributes:
        login: the reviewer.
        association: the reviewer's GitHub ``author_association``.
        bot: whether GitHub reports the reviewer as a bot account.
    """

    login: str
    association: str
    bot: bool


@dataclass(frozen=True)
class PullRequest:
    """
    Attributes:
        number: the merged pull request.
        url: its URL.
        author: its author's login.
        approvals: every approving review it carries.
    """

    number: int
    url: str
    author: str
    approvals: tuple[Approval, ...]


@dataclass(frozen=True)
class Probe:
    """
    Attributes:
        ok: whether the production URL answered successfully.
        detail: the status line or the error.
    """

    ok: bool
    detail: str


class Sources(Protocol):
    def ci_runs(self) -> list[CiRun]:
        """
        Returns:
            The deploy runs on upstream ``main``, newest first.
        """
        ...

    def release(self, role: str) -> Release:
        """Args:
            role: the role id.

        Returns:
            The role's release history.
        """
        ...

    def pull_requests(self, role: str) -> list[PullRequest]:
        """Args:
            role: the role id.

        Returns:
            Merged pull requests touching the role, newest first.
        """
        ...

    def probe(self, url: str) -> Probe:
        """Args:
            url: the production URL of a role.

        Returns:
            The probe's answer at the time of the call.
        """
        ...
