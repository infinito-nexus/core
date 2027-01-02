from __future__ import annotations

from utils.roles.lifecycle_evidence.model import (
    Approval,
    CiRun,
    Hotfix,
    Outcome,
    Probe,
    PullRequest,
    Release,
)


class RecordedSources:
    def __init__(self, data: dict) -> None:
        """
        Args:
            data: recorded evidence with the keys ``ci_runs`` (list of
                ``{url, outcomes: {role: {state, url}}}``, newest first),
                ``releases`` (``{role: {tag, url, hotfixes: [{sha, url,
                reason}]}}``), ``pull_requests`` (``{role: [{number, url,
                author, approvals: [{login, association, bot}]}]}``) and
                ``probes`` (``{url: {ok, detail}}``). A role or URL the data
                leaves out has no release, no pull request, and a failed probe.
        """
        self._data = data

    def ci_runs(self) -> list[CiRun]:
        return [
            CiRun(
                run["url"],
                {
                    role: Outcome(outcome["state"], outcome["url"])
                    for role, outcome in run["outcomes"].items()
                },
            )
            for run in self._data["ci_runs"]
        ]

    def release(self, role: str) -> Release:
        raw = self._data["releases"].get(role)
        if raw is None:
            return Release(None, "", ())
        return Release(
            raw["tag"],
            raw["url"],
            tuple(Hotfix(h["sha"], h["url"], h["reason"]) for h in raw["hotfixes"]),
        )

    def pull_requests(self, role: str) -> list[PullRequest]:
        return [
            PullRequest(
                pull["number"],
                pull["url"],
                pull["author"],
                tuple(
                    Approval(a["login"], a["association"], a["bot"])
                    for a in pull["approvals"]
                ),
            )
            for pull in self._data["pull_requests"].get(role, [])
        ]

    def probe(self, url: str) -> Probe:
        raw = self._data["probes"].get(url)
        if raw is None:
            return Probe(False, f"no probe recorded for {url}")
        return Probe(raw["ok"], raw["detail"])
