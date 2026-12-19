import json
import os
import sys
import urllib.request
from pathlib import Path

API = "https://api.github.com/repos/{repo}/commits/{sha}/check-runs?per_page=100&page={page}"
GREEN = frozenset({"success", "skipped", "neutral"})


def verdict(runs: list[dict]) -> bool | None:
    """
    Args:
        runs: the check runs GitHub lists for one commit.

    Returns:
        True when every run completed green, False when one completed
        otherwise, None while one still runs or when there is none.
    """
    if not runs or any(run.get("status") != "completed" for run in runs):
        return None
    return all(run.get("conclusion") in GREEN for run in runs)


def fetch(repo: str, sha: str) -> list[dict]:
    """
    Args:
        repo: the upstream repository as owner/name.
        sha: a commit id.

    Returns:
        Every check run of that commit, read page by page.
    """
    runs: list[dict] = []
    page = 1
    while True:
        request = urllib.request.Request(  # noqa: S310 - fixed https URL of the GitHub API
            API.format(repo=repo, sha=sha, page=page),
            headers={"Accept": "application/vnd.github+json"},
        )
        token = os.environ.get("GITHUB_TOKEN")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 - fixed https URL of the GitHub API
            body = json.load(response)
        batch = body.get("check_runs", [])
        runs += batch
        if not batch or len(runs) >= body.get("total_count", 0):
            return runs
        page += 1


def main(argv: list[str]) -> int:
    """
    Args:
        argv: the upstream repository as owner/name, then the commit id
            passledger's base-proof passes as {sha}.

    Returns:
        0 when that commit's CI completed green, 1 otherwise or when GitHub
        cannot be asked. A final verdict is kept in base/<sha> beside the
        ledger passledger names in PASSLEDGER_DB, so each commit is asked once.
    """
    repo, sha = argv
    ledger = os.environ.get("PASSLEDGER_DB")
    cache = Path(ledger).parent / "base" / sha if ledger else None
    if cache is not None and cache.is_file():
        state = cache.read_text(encoding="utf-8")  # nocheck: cache-read
        return 0 if state.strip() == "green" else 1
    try:
        result = verdict(fetch(repo, sha))
    except (OSError, ValueError):
        return 1
    if cache is not None and result is not None:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text("green\n" if result else "red\n", encoding="utf-8")
    return 0 if result else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
