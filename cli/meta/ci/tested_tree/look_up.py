from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from cli.meta.ci.tested_tree import rules

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from datetime import datetime

PAGE = 100


@dataclass(frozen=True)
class Push:
    """
    Args:
        repository: owner and name of this repository.
        before: commit main stood at.
        commit: commit main moved to.
        images: path of the images in the registry, without the distribution.
        distros: distributions main needs an image of.
    """

    repository: str
    before: str
    commit: str
    images: str
    distros: tuple[str, ...]


@dataclass(frozen=True)
class GreenRun:
    """
    Args:
        url: page of the run.
        pull: number of the pull request.
        digests: image digest of each distribution.
    """

    url: str
    pull: int
    digests: dict[str, str]


@dataclass(frozen=True)
class Repository:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        name: owner and name of the repository.
    """

    gh: Callable[[Sequence[str]], bytes]
    name: str

    def raw(self, path: str) -> bytes:
        return self.gh(["api", f"repos/{self.name}/{path}"])

    def get(self, path: str) -> Any:
        return json.loads(self.raw(path))

    def tree(self, commit: str) -> str:
        return self.get(f"git/commits/{commit}")["tree"]["sha"]

    def workflows(self, tree: str) -> str:
        return rules.workflow_folder(self.get(f"git/trees/{tree}"))

    def jobs(self, run: int) -> list[Any]:
        jobs: list[Any] = []
        counted: dict[str, Any] = {}
        page = 0
        while len(jobs) == page * PAGE:
            page += 1
            counted = self.get(
                f"actions/runs/{run}/jobs?filter=latest&per_page={PAGE}&page={page}"
            )
            jobs += counted["jobs"]
        return rules.complete({**counted, "jobs": jobs}, "jobs")


def look_up(
    gh: Callable[[Sequence[str]], bytes],
    digest_of: Callable[[str, str], str | None],
    push: Push,
    now: datetime,
) -> GreenRun:
    """Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        digest_of: returns the digest the registry serves for an image and a
            tag or digest, ``None`` when there is none or no clear answer.
        push: the push that moved main.
        now: time of the decision.

    Returns:
        The newest run whose result main may take over.

    Raises:
        RefusedError: no run meets every condition; it names the one the newest run
            that tested something misses.
    """
    repository = Repository(gh, push.repository)
    pull = rules.merged_pull(
        repository.get(f"commits/{push.commit}/pulls"), push.repository, push.commit
    )
    number = pull["number"]
    main_tree = repository.tree(push.commit)
    before_tree = repository.tree(push.before)
    if repository.workflows(main_tree) != repository.workflows(before_tree):
        raise rules.RefusedError("the push changes the workflow files")

    listed = rules.complete(
        repository.get(
            f"actions/workflows/{rules.ENTRY.rsplit('/', 1)[1]}/runs"
            f"?head_sha={pull['head']['sha']}&event={rules.EVENT}&per_page={PAGE}"
        ),
        "workflow_runs",
    )
    same_tree = [
        (run, commit)
        for run in rules.runs_of_pull(listed, push.repository, pull)
        if (commit := rules.tested_commit(run, push.repository, number))
        and repository.tree(commit) == main_tree
    ]
    if not same_tree:
        raise rules.RefusedError(
            f"no run of pull request #{number} tested this very tree"
        )

    refusals: list[rules.RefusedError] = []
    for run, commit in same_tree:
        try:
            recorder = rules.green_recorder(repository.jobs(run["id"]), now)
            log = repository.raw(f"actions/jobs/{recorder}/logs").decode()
            digests = rules.recorded_images(log, push.distros)
            _require_images(digest_of, push.images, commit, digests)
        except rules.RedError:
            raise
        except rules.RefusedError as refused:
            refusals.append(refused)
            continue
        return GreenRun(run["html_url"], number, digests)
    raise _telling(refusals)


def _telling(refusals: list[rules.RefusedError]) -> rules.RefusedError:
    """Args:
        refusals: why each run was refused, the newest run first.

    Returns:
        The one of the newest run that tested something, else the first.
    """
    return next(
        (it for it in refusals if not isinstance(it, rules.IdleError)), refusals[0]
    )


def _require_images(
    digest_of: Callable[[str, str], str | None],
    images: str,
    commit: str,
    digests: dict[str, str],
) -> None:
    for distro, digest in digests.items():
        image = f"{images}/{distro}"
        if digest_of(image, digest) != digest:
            raise rules.RefusedError(f"the registry shows no {distro} image of the run")
        if digest_of(image, f"ci-{commit}") != digest:
            raise rules.RefusedError(
                f"the tag of the {distro} image no longer leads to the image of the run"
            )
