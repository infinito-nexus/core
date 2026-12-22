from __future__ import annotations

import io
import json
import subprocess
from collections import Counter
from contextlib import redirect_stdout
from dataclasses import replace

from cli.contributing.update.supersede import pulls
from cli.contributing.update.supersede import sweep as sweep_module
from utils.roles.mapping import ROLE_FILE_META_SERVICES

REPO = "infinito-nexus/core"
BOT = "infinito-nexus-updater[bot]"
COLLECTOR = "infinito-nexus-merge[bot]"
STREAM = "update/version-sources-dsk-gnt-codex"
FILES = [f"roles/a/{ROLE_FILE_META_SERVICES}", f"roles/b/{ROLE_FILE_META_SERVICES}"]
EXTRA_FILE = f"roles/c/{ROLE_FILE_META_SERVICES}"
CI = pulls.CI_WORKFLOW
HELPER = ".github/workflows/entry-cancel-superseded.yml"
FAILED = [("completed", "failure", CI), ("completed", "cancelled", CI)]
APP = "app"
RUNS = "runs"


def pull_request(number, **overrides):
    pr = {
        "number": number,
        "user": {"login": BOT},
        "head": {
            "ref": f"{STREAM}-2026121{number % 10}-abc123{number % 10}",
            "sha": f"sha{number}",
            "repo": {"full_name": REPO},
        },
        "base": {"ref": "main"},
    }
    pr.update(overrides)
    return pr


def number_of(path):
    return int(path.split("/")[4])


def refused(args):
    return subprocess.CalledProcessError(1, ["gh", *args], stderr=b"HTTP 403")


class FakeGh:
    """
    Args:
        prs: the open pull requests.
        files: changed file names per pull request number.
        runs: ``(status, conclusion, workflow path)`` triples per head sha.

    Attributes:
        app: the runner with the App token, refused on the Actions API.
        runs_gh: the runner with the runs token, refused on everything else.
        commits: ``(login, subject)`` pairs per pull request number.
        comments: ``(login, body)`` pairs per pull request number.
        fresh: see ``fresh_pull``.
        later_runs: runs per head sha served from its second lookup on.
        steps: failed step names per run id, a run's id being its position
            in its ``runs`` list, counted from 1; none for every run at first.
        mergeable: ``mergeable`` per pull request number.
        lag: how many base commits every head lacks.
        calls: ``(token, args)`` per call.
        writes: the arguments of every writing call.
    """

    def __init__(self, prs, files, runs):
        self.prs = prs
        self.files = files
        self.runs = runs
        self.commits = {pr["number"]: [(BOT, "update")] for pr in prs}
        self.comments = {pr["number"]: [] for pr in prs}
        self.fresh = {}
        self.later_runs = {}
        self.steps = {
            index: [] for listed in runs.values() for index in range(1, len(listed) + 1)
        }
        self.mergeable = {pr["number"]: True for pr in prs}
        self.lag = 0
        self.run_reads = Counter()
        self.calls = []
        self.writes = []
        self.app = lambda args: self.serve(APP, args)
        self.runs_gh = lambda args: self.serve(RUNS, args)

    def serve(self, token, args):
        self.calls.append((token, list(args)))
        actions = any("/actions/" in arg for arg in args)
        if actions != (token == RUNS):
            raise refused(args)
        if "--method" in args:
            self.writes.append(list(args))
            return b"{}"
        if len(args) == 2:
            return json.dumps(self.fresh_pull(number_of(args[1]))).encode()
        if "/compare/" in args[1]:
            return json.dumps({"behind_by": self.lag, "base": "b" * 40}).encode()
        rows = self.rows(args[2])
        return "\n".join(json.dumps(row) for row in rows).encode()

    def fresh_pull(self, number):
        """
        Returns:
            the pull request as GitHub serves it now: ``fresh[number]`` holds
            ``(state, sha)`` pairs, one consumed per lookup, the last one
            repeating; without an entry it is open at its listed head.
        """
        if number in self.fresh:
            states = self.fresh[number]
            state, sha = states.pop(0) if len(states) > 1 else states[0]
        else:
            listed = next(pr for pr in self.prs if pr["number"] == number)
            state, sha = "open", listed["head"]["sha"]
        return {
            "state": state,
            "draft": False,
            "mergeable": self.mergeable[number],
            "head": {"sha": sha},
            "base": {"ref": "main"},
        }

    def rows(self, path):
        if path.startswith(f"repos/{REPO}/pulls?"):
            return self.prs
        if "/files?" in path:
            return [
                {"filename": name, "previous_filename": None}
                for name in self.files[number_of(path)]
            ]
        if "/commits?" in path:
            return self.commit_rows(number_of(path))
        if "/jobs?" in path:
            run_id = int(path.split("/")[5])
            return [{"name": name} for name in self.steps[run_id]]
        if "/actions/runs?" in path:
            return self.run_rows(path.split("head_sha=")[1].split("&")[0])
        return [
            {"login": login, "body": body}
            for login, body in self.comments[number_of(path)]
        ]

    def run_rows(self, sha):
        self.run_reads[sha] += 1
        if self.run_reads[sha] > 1 and sha in self.later_runs:
            runs = self.later_runs[sha]
        elif sha in self.runs:
            runs = self.runs[sha]
        else:
            runs = []
        return [
            {"id": index, "status": run[0], "conclusion": run[1], "path": run[2]}
            for index, run in enumerate(runs, start=1)
        ]

    def commit_rows(self, number):
        return [
            {"sha": f"c{number}{index}0000", "login": login, "subject": subject}
            for index, (login, subject) in enumerate(self.commits[number])
        ]

    def closed(self):
        return [
            int(call[3].rsplit("/", 1)[1]) for call in self.writes if call[2] == "PATCH"
        ]

    def posted(self):
        return [
            (int(call[3].split("/")[-2]), call[-1])
            for call in self.writes
            if call[2] == "POST"
        ]


def context(gh, dry_run):
    return sweep_module.Sweep(
        gh=gh.app,
        runs_gh=gh.runs_gh,
        repo=REPO,
        author=BOT,
        collector=COLLECTOR,
        base_merge=False,
        confirmed=None,
        dry_run=dry_run,
    )


def via(gh, needle):
    return {token for token, args in gh.calls if any(needle in arg for arg in args)}


def sweep(gh, dry_run, **overrides):
    with redirect_stdout(io.StringIO()):
        return list(sweep_module.sweep(replace(context(gh, dry_run), **overrides)))


FAILED_PAIR = {
    "files": {1: FILES, 2: FILES},
    "runs": {"sha1": FAILED},
    "commits": {},
    "comments": {},
}


def failed_pair(**overrides):
    case = {**FAILED_PAIR, **overrides}
    gh = FakeGh([pull_request(1), pull_request(2)], case["files"], case["runs"])
    gh.commits = {**gh.commits, **case["commits"]}
    gh.comments = {**gh.comments, **case["comments"]}
    return gh
