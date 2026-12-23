from __future__ import annotations

import json
import re
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import TYPE_CHECKING

from cli.administration.deploy.ci.gh import _gh, fetch_jobs
from cli.administration.deploy.ci.runs import parse_role_statuses, parse_role_urls
from utils.roles.lifecycle_evidence.criteria.ci import SUCCESS
from utils.roles.lifecycle_evidence.criteria.release import OWN_TREES, hotfix_reason
from utils.roles.lifecycle_evidence.model import (
    Approval,
    CiRun,
    Hotfix,
    Outcome,
    Probe,
    PullRequest,
    Release,
)
from utils.tests.layout import STATIC_KINDS

if TYPE_CHECKING:
    from pathlib import Path

DEDICATED_MODES = ("docker", "host")
MAIN = "main"
PROBE_AGENT = "infinito-lifecycle-evidence"
HOSTNAME = re.compile(
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*"
)


def run_outcomes(jobs: list[dict]) -> dict[str, Outcome]:
    """Args:
        jobs: one run's jobs, as ``gh run view --json jobs`` returns them.

    Returns:
        Role id to the outcome of its dedicated (compose or host) deploy jobs,
        worst first, so one red shard is never hidden by a green one.
    """
    statuses = parse_role_statuses(jobs)
    urls = parse_role_urls(jobs)
    outcomes: dict[str, Outcome] = {}
    for role, modes in statuses.items():
        present = [mode for mode in DEDICATED_MODES if mode in modes]
        if not present:
            continue
        red = [mode for mode in present if modes[mode] != SUCCESS]
        pick = red[0] if red else present[0]
        outcomes[role] = Outcome(modes[pick], urls.get(role, {}).get(pick, ""))
    return outcomes


def probe_refusal(url: str, domain: str) -> str | None:
    """Args:
        url: the production URL a criterion asks the probe for.
        domain: the production instance's ``DOMAIN_PRIMARY``.

    Returns:
        Why the probe must not open *url*, ``None`` when it is exactly
        ``https://<host>/`` with *host* a hostname on *domain*.
    """
    host = url.removeprefix("https://").removesuffix("/")
    if url != f"https://{host}/" or not HOSTNAME.fullmatch(host):
        return f"refused: {url} is no bare https://<host>/ URL"
    name, zone = host.lower(), domain.lower()
    if name != zone and not name.endswith(f".{zone}"):
        return f"refused: {host} is not on the production domain {domain}"
    return None


def https_opener() -> urllib.request.OpenerDirector:
    """
    Returns:
        An opener that follows redirects and honours proxies like ``urlopen``,
        but handles ``https`` alone, so no hop reaches a file or plain-HTTP URL.
    """
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.ProxyHandler(),
        urllib.request.UnknownHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPRedirectHandler(),
        urllib.request.HTTPErrorProcessor(),
        urllib.request.HTTPSHandler(),
    ):
        opener.add_handler(handler)
    opener.addheaders = [("User-Agent", PROBE_AGENT)]
    return opener


@dataclass(frozen=True)
class LiveConfig:
    """
    Attributes:
        repo: ``owner/repo`` of the upstream repository.
        scan_runs: how many completed runs on ``main`` to read.
        history_depth: how many commits touching a role, its unit,
            integration, lint and external tests aside, to follow to their
            pull requests.
        probe_timeout: seconds a production probe may take.
        git_root: the checkout holding the tags and the history.
        domain: the production instance's ``DOMAIN_PRIMARY``, the only zone
            the probe opens URLs in.
    """

    repo: str
    scan_runs: int
    history_depth: int
    probe_timeout: float
    git_root: Path
    domain: str


class LiveSources:
    def __init__(self, config: LiveConfig) -> None:
        self._config = config
        self._runs: list[CiRun] | None = None
        self._tag_list: list[str] | None = None
        self._pulls: dict[str, list[dict]] = {}

    def _git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=self._config.git_root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def _api(self, path: str) -> object:
        return json.loads(_gh(["api", path]))

    def ci_runs(self) -> list[CiRun]:
        if self._runs is None:
            self._runs = self._fetch_runs()
        return self._runs

    def _fetch_runs(self) -> list[CiRun]:
        listed = json.loads(
            _gh(
                [
                    "run",
                    "list",
                    "--branch",
                    MAIN,
                    "--status",
                    "completed",
                    "-L",
                    str(self._config.scan_runs),
                    "--json",
                    "databaseId,url",
                ],
                repo=self._config.repo,
            )
        )
        runs = []
        for run in listed:
            jobs = fetch_jobs(str(run["databaseId"]), self._config.repo)
            outcomes = run_outcomes(jobs)
            if outcomes:
                runs.append(CiRun(run["url"], outcomes))
        return runs

    def _tags(self) -> list[str]:
        if self._tag_list is None:
            self._tag_list = self._git(
                "tag", "--merged", "HEAD", "--sort=-creatordate"
            ).split()
        return self._tag_list

    def _holds(self, tag: str, role: str) -> bool:
        probe = subprocess.run(
            ["git", "cat-file", "-e", f"{tag}:roles/{role}"],
            cwd=self._config.git_root,
            check=False,
            capture_output=True,
        )
        return probe.returncode == 0

    def _pulls_of(self, sha: str) -> list[dict]:
        if sha not in self._pulls:
            pulls = self._api(f"repos/{self._config.repo}/commits/{sha}/pulls")
            self._pulls[sha] = pulls if isinstance(pulls, list) else []
        return self._pulls[sha]

    def release(self, role: str) -> Release:
        tag = next((t for t in self._tags() if self._holds(t, role)), None)
        if tag is None:
            return Release(None, "", ())
        trees = [f"roles/{role}/{tree}" for tree in OWN_TREES]
        shas = self._git("log", "--format=%H", f"{tag}..HEAD", "--", *trees).split()
        hotfixes = []
        for sha in shas:
            for pull in self._pulls_of(sha):
                labels = [label["name"] for label in pull.get("labels", [])]
                reason = hotfix_reason(labels)
                if reason:
                    hotfixes.append(Hotfix(sha, pull["html_url"], reason))
                    break
        url = f"https://github.com/{self._config.repo}/releases/tag/{tag}"
        return Release(tag, url, tuple(hotfixes))

    def pull_requests(self, role: str) -> list[PullRequest]:
        depth = str(self._config.history_depth)
        tests = [f":(exclude)roles/{role}/tests/{kind}" for kind in STATIC_KINDS]
        shas = self._git(
            "log", "--format=%H", "-n", depth, "--", f"roles/{role}", *tests
        )
        seen: dict[int, PullRequest] = {}
        for sha in shas.split():
            for pull in self._pulls_of(sha):
                if pull.get("merged_at") and pull["number"] not in seen:
                    seen[pull["number"]] = self._pull(pull)
        return list(seen.values())

    def _pull(self, pull: dict) -> PullRequest:
        reviews = self._api(f"repos/{self._config.repo}/pulls/{pull['number']}/reviews")
        approvals = tuple(
            Approval(
                r["user"]["login"],
                r["author_association"],
                r["user"]["type"] == "Bot",
            )
            for r in (reviews if isinstance(reviews, list) else [])
            if r.get("state") == "APPROVED" and r.get("user")
        )
        return PullRequest(
            pull["number"], pull["html_url"], pull["user"]["login"], approvals
        )

    def probe(self, url: str) -> Probe:
        refusal = probe_refusal(url, self._config.domain)
        if refusal is not None:
            return Probe(False, refusal)
        try:
            with https_opener().open(url, timeout=self._config.probe_timeout) as answer:
                return Probe(200 <= answer.status < 400, f"HTTP {answer.status}")
        except urllib.error.HTTPError as exc:
            return Probe(False, f"HTTP {exc.code}")
        except (urllib.error.URLError, TimeoutError) as exc:
            return Probe(False, f"unreachable: {exc}")
