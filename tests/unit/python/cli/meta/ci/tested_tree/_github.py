from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

from cli.meta.ci.tested_tree import rules
from cli.meta.ci.tested_tree.look_up import Push

if TYPE_CHECKING:
    from collections.abc import Sequence

REPO = "acme/core"
IMAGES = "ghcr.io/acme/core"
DISTROS = ("arch", "debian")
BEFORE = "b" * 40
COMMIT = "c" * 40
HEAD = "d" * 40
TESTED = "e" * 40
OTHER = "f" * 40
PULL = 7
RUN = 100
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
MORNING = "2026-12-20T09:00:00Z"
DIGESTS = {"arch": "sha256:" + "1" * 64, "debian": "sha256:" + "2" * 64}
SAMPLES = "🧩 Render the role skeleton sample roles"
STAMP = "💾 Save the ansible-lint stamp of a green run"
JOBS = {
    "🔎 Detect PR scope": {},
    "ci-orchestrator / lint / 🧹 Lint": {SAMPLES: "skipped", STAMP: "success"},
    "ci-orchestrator / test / 🧪 Test unit": {SAMPLES: "skipped"},
    "ci-orchestrator / test / 🧪 Test": {},
    "ci-orchestrator / build-ci-images / 💿 Images amd64": {},
    rules.RECORDER: {},
    "ci-orchestrator / 0️⃣ Batch / a role": {},
}


def reused(commit: str, number: int) -> list[dict]:
    """Args:
        commit: merge commit GitHub notes for the called workflows.
        number: number of the pull request.

    Returns:
        The called workflows of a run, one of another repository included.
    """
    return [
        {
            "path": f"{REPO}/.github/workflows/{name}@{commit}",
            "sha": commit,
            "ref": f"refs/pull/{number}/merge",
        }
        for name in (*rules.GROUPS.values(), "call-orchestrator.yml")
    ] + [{"path": "other/repo/.github/workflows/call-lint.yml@v1", "sha": OTHER}]


class GitHub:
    """
    Attributes:
        registry: the digest served for an image with its tag or digest.
    """

    def __init__(self) -> None:
        self.pulls = [
            {
                "number": PULL,
                "merged_at": MORNING,
                "merge_commit_sha": COMMIT,
                "base": {"ref": "main", "repo": {"full_name": REPO}},
                "head": {"sha": HEAD, "repo": {"full_name": REPO}},
            }
        ]
        self.trees = {BEFORE: "tree-before", COMMIT: "tree-main", TESTED: "tree-main"}
        self.workflows = {"tree-before": "flows", "tree-main": "flows"}
        self.runs = [self.run(RUN)]
        self.jobs = {RUN: self.green_jobs(RUN)}
        self.logs = {RUN: self.log(DIGESTS)}
        self.registry = {
            f"{IMAGES}/{distro}{reference}": digest
            for distro, digest in DIGESTS.items()
            for reference in (f"@{digest}", f"@ci-{TESTED}")
        }
        self.asked: list[str] = []

    @staticmethod
    def run(run: int, **changes: object) -> dict:
        return {
            "id": run,
            "event": "pull_request",
            "path": rules.ENTRY,
            "head_sha": HEAD,
            "html_url": f"https://github.com/{REPO}/actions/runs/{run}",
            "repository": {"full_name": REPO},
            "head_repository": {"full_name": REPO},
            "referenced_workflows": reused(TESTED, PULL),
            **changes,
        }

    @staticmethod
    def green_jobs(run: int) -> list[dict]:
        return [
            {
                "id": run * 1000 + index,
                "name": name,
                "conclusion": "success",
                "completed_at": MORNING,
                "steps": [
                    {"name": step, "conclusion": conclusion}
                    for step, conclusion in steps.items()
                ],
            }
            for index, (name, steps) in enumerate(JOBS.items())
        ]

    @staticmethod
    def log(digests: dict[str, str]) -> str:
        lines = [
            f"{MORNING} ci-image {name} {value}" for name, value in digests.items()
        ]
        return "\n".join([f"{MORNING} 🏗️ tagging", *lines, f"{MORNING} done"])

    def job(self, name: str) -> dict:
        [job] = [job for job in self.jobs[RUN] if job["name"] == name]
        return job

    def step(self, job: str, name: str) -> dict:
        [step] = [step for step in self.job(job)["steps"] if step["name"] == name]
        return step

    def digest_of(self, image: str, reference: str) -> str | None:
        return self.registry.get(f"{image}@{reference}")

    def __call__(self, args: Sequence[str]) -> bytes:
        [command, path] = args
        if command != "api":
            raise AssertionError(f"unexpected command: {command}")
        self.asked.append(path)
        if path.endswith("/logs"):
            return self.recorded(int(path.split("/")[-2])).encode()
        return json.dumps(self.answer(path)).encode()

    def recorded(self, job: int) -> str:
        [name] = [
            entry["name"]
            for jobs in self.jobs.values()
            for entry in jobs
            if entry["id"] == job
        ]
        if name != rules.RECORDER:
            raise AssertionError(f"read the log of {name}")
        return self.logs[job // 1000]

    def answer(self, path: str) -> object:
        url = urlsplit(path)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        match url.path.removeprefix(f"repos/{REPO}/").split("/"):
            case ["commits", commit, "pulls"] if commit == COMMIT:
                return self.pulls
            case ["git", "commits", commit]:
                return {"tree": {"sha": self.trees[commit]}}
            case ["git", "trees", tree]:
                folder = {"path": ".github", "sha": self.workflows[tree]}
                return {"truncated": False, "tree": [{"path": "a", "sha": "a"}, folder]}
            case ["actions", "workflows", _, "runs"]:
                return {"total_count": len(self.runs), "workflow_runs": self.runs}
            case ["actions", "runs", run, "jobs"]:
                jobs = self.jobs[int(run)]
                size, page = int(query["per_page"]), int(query["page"])
                return {
                    "total_count": len(jobs),
                    "jobs": jobs[(page - 1) * size : page * size],
                }
        raise AssertionError(f"unexpected question: {path}")


PUSH = Push(REPO, BEFORE, COMMIT, IMAGES, DISTROS)
