from __future__ import annotations

import datetime
import json
import pathlib
import re

_RUN_URL = re.compile(r"\S+/actions/runs/\d+")


def _entries(path: str) -> list[dict]:
    """Args:
    path: the ledger file; a missing one is an empty ledger.

    Returns:
        every recorded dispatch, oldest first.
    """
    file = pathlib.Path(path)
    if not file.exists():
        return []
    return json.loads(file.read_text(encoding="utf-8"))  # nocheck: cache-read


def chain(path: str, repo: str, branch: str) -> list[str]:
    """Args:
    path: the ledger file.
    repo: ``owner/repo`` the dispatches went to.
    branch: the branch they deployed.

    Returns:
        every run of that branch's chain, deduplicated, most recent first:
        each dispatched run ahead of the runs its line was built from.
    """
    refs = [
        ref
        for entry in reversed(_entries(path))
        if entry["repo"] == repo and entry["branch"] == branch
        for ref in [entry["run"], *entry["sources"]]
        if ref
    ]
    return list(dict.fromkeys(refs))


def record(
    path: str,
    *,
    repo: str,
    branch: str,
    output: str,
    sources: list[str],
    tokens: int,
) -> dict:
    """Args:
    path: the ledger file, created with its directory when missing.
    repo: ``owner/repo`` the dispatch went to.
    branch: the branch it deploys.
    output: what the dispatch printed, which names the new run when gh does.
    sources: the runs the line was built from.
    tokens: the token count of the priority line.

    Returns:
        the entry appended, its ``run`` ``""`` when *output* names none.
    """
    found = _RUN_URL.search(output)
    entry = {
        "branch": branch,
        "repo": repo,
        "run": found.group(0) if found else "",
        "dispatched": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
        "sources": sources,
        "tokens": tokens,
    }
    file = pathlib.Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(
        json.dumps([*_entries(path), entry], indent=2) + "\n", encoding="utf-8"
    )
    return entry
