"""Open (or comment on) a 'CI failure: <role>' issue per role whose deploy failed, linking the run artifacts and inlining the decisive rescue excerpt, and close the issues whose failed deploys all passed since."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

from cli.meta.ci.failure_rows import (
    RED,
    Deploy,
    Failure,
    artifact_name,
    deploy_row,
    deploys,
    issue_body,
    issue_row,
    judge,
    read_report,
    settled_body,
)
from utils.cache.files import read_text
from utils.cache.variants import get_variant_overrides_only
from utils.github.installation_stop import conclusion

_DECISIVE_FILES = ("error-context.md", "meta.txt", "containers.txt")
_TITLE = "CI failure: {role}"
_LABEL = "💥 ci-failure"
_JOBS_PAGE = 30
_FULL_PAGE = 100


def failed_roles(jobs: list[dict]) -> dict[str, list[Failure]]:
    """Map role -> [:class:`Failure`] for every failed deploy job.

    A deploy job is titled ``<mode glyph><network glyph><vpn glyph><distro
    glyph><filesystem glyph><architecture glyph><display name> <variant>``
    behind the caller path of its batch (``0️⃣ Batch ⭐ / ``); a title from an
    older run may instead end in a ⭐ of its own. The middle is resolved
    through the display-name codec rather than matched as a raw role id: job
    names carry display names, so a regex over ``web-app-…`` silently matched
    nothing and every failure went unreported.
    """
    out: dict[str, list[Failure]] = {}
    for job in jobs:
        deploy = deploy_row(job)
        if deploy is not None and job.get("conclusion") in RED:
            role, row = deploy
            out.setdefault(role, []).append(row)
    return out


def decisive_excerpt(rescue_dir: Path, *, max_lines: int = 40) -> str:
    """First error-context / meta / containers file in *rescue_dir*, truncated."""
    for wanted in _DECISIVE_FILES:
        for path in sorted(rescue_dir.rglob(wanted)):
            try:
                lines = read_text(str(path)).splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            body = "\n".join(lines[:max_lines])
            if body.strip():
                more = "\n... (truncated)" if len(lines) > max_lines else ""
                return f"`{path.name}`:\n```\n{body}{more}\n```"
    return "_No decisive rescue file captured (container torn down before capture)._"


def _gh(args: list[str]) -> str:
    done = subprocess.run(["gh", *args], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        sys.stderr.write(done.stderr)
        raise subprocess.CalledProcessError(
            done.returncode, done.args, done.stdout, done.stderr
        )
    return done.stdout


def _existing_issue(repo: str, role: str) -> int | None:
    out = _gh(
        [
            "issue",
            "list",
            "--repo",
            repo,
            "--state",
            "open",
            "--label",
            _LABEL,
            "--search",
            _TITLE.format(role=role),
            "--json",
            "number,title",
        ]
    )
    for issue in json.loads(out or "[]"):
        if issue.get("title") == _TITLE.format(role=role):
            return int(issue["number"])
    return None


def _listing(path: str, query: str) -> list[dict]:
    """
    Args:
        path: API path of a paged list.
        query: jq filter that yields one object per entry.

    Returns:
        The objects of every page.
    """
    out = _gh(["api", "--paginate", path, "--jq", query])
    return [json.loads(line) for line in out.split("\n") if line.strip()]


def _jobs(run_id: str, repo: str, page: int) -> list[dict]:
    jobs = _listing(
        f"repos/{repo}/actions/runs/{run_id}/jobs?per_page={page}",
        ".jobs[] | {name, conclusion, html_url, "
        'steps: [.steps[]? | select(.conclusion == "failure") | {name, conclusion}]}',
    )
    return [{**job, "conclusion": conclusion(job)} for job in jobs]


def list_jobs(run_id: str, repo: str) -> list[dict]:
    return _jobs(run_id, repo, _JOBS_PAGE)


def earlier_jobs(run_id: str, repo: str) -> list[dict]:
    """
    Args:
        run_id: id of a finished run.
        repo: ``owner/name``.

    Returns:
        Its jobs, read in full pages to spare requests, and in the pages of
        list_jobs() when GitHub does not serve a full one.
    """
    try:
        return _jobs(run_id, repo, _FULL_PAGE)
    except subprocess.CalledProcessError:
        return list_jobs(run_id, repo)


def report(run_id: str, repo: str, roles: dict[str, list[Failure]]) -> None:
    if not roles:
        print("No failed deploy roles.")
        return
    _gh(
        [
            "label",
            "create",
            _LABEL,
            "--repo",
            repo,
            "--force",
            "--color",
            "d73a4a",
            "--description",
            "A role deploy failed on main",
        ]
    )
    run_url = f"https://github.com/{repo}/actions/runs/{run_id}"
    for role, failures in sorted(roles.items()):
        dest = Path(f"rescue-{role}")
        excerpt = _download_excerpt(repo, run_id, role, failures, dest)
        body = issue_body(role, failures, run_url=run_url, excerpt=excerpt)
        number = _existing_issue(repo, role)
        if number is None:
            _gh(
                [
                    "issue",
                    "create",
                    "--repo",
                    repo,
                    "--label",
                    _LABEL,
                    "--title",
                    _TITLE.format(role=role),
                    "--body",
                    body,
                ]
            )
            print(f"opened issue for {role}")
        else:
            _gh(["issue", "comment", str(number), "--repo", repo, "--body", body])
            print(f"commented on #{number} for {role}")


def has_snapshot(dest: Path) -> bool:
    """Whether any artifact under *dest* holds a rescue snapshot.

    Both rescue collectors write below ``<distro>/<app>/`` of the artifact,
    while the host metrics log sits at its root on every run, green or red.
    A file one folder deep inside an artifact is therefore real capture
    content; a root file alone is not.
    """
    return any(path.is_file() for path in dest.glob("*/*/**/*"))


def _download_excerpt(
    repo: str, run_id: str, role: str, failures: list[Failure], dest: Path
) -> str:
    for failure in failures:
        name = artifact_name(role, failure)
        try:
            _gh(
                [
                    "run",
                    "download",
                    run_id,
                    "--repo",
                    repo,
                    "-n",
                    name,
                    "-D",
                    str(dest / name),
                ]
            )
        except subprocess.CalledProcessError:
            continue
    return decisive_excerpt(dest) if has_snapshot(dest) else _NO_SNAPSHOT


_NO_SNAPSHOT = "_No rescue snapshot was captured for this role._"


def recorded_rows(
    issue: dict, repo: str, author: str, variants: dict[str, list[dict]]
) -> tuple[str, list[tuple[int, Failure]]]:
    """
    Args:
        issue: one open issue with the label of this program.
        repo: ``owner/name``.
        author: login of the account this program runs as.
        variants: the variants every role declares.

    Returns:
        The role of the report, and the run id and combination of every row
        *author* wrote into its body and comments. An issue this program must
        not settle raises ValueError with the reason.
    """
    if issue["author"] != author:
        raise ValueError(f"{author} did not open it")
    if issue["state_reason"] == "reopened":
        raise ValueError("somebody reopened it")
    texts = [issue["body"]]
    if issue["comments"]:
        texts += [
            comment["body"]
            for comment in _listing(
                f"repos/{repo}/issues/{issue['number']}/comments?per_page=100",
                ".[] | {author: .user.login, body}",
            )
            if comment["author"] == author
        ]
    first, *later = map(read_report, texts)
    if first is None or issue["title"] != _TITLE.format(role=first.role):
        raise ValueError("its title and body are no report of this program")
    reports = [first, *(found for found in later if found is not None)]
    if any(found.role != first.role for found in reports):
        raise ValueError("its comments report another role")
    if first.role not in variants:
        raise ValueError(f"the role {first.role} is gone")
    return first.role, [
        (int(found.run_url.rsplit("/", 1)[-1]), row)
        for found in reports
        for row in found.failures
    ]


def finished_runs(run_id: str, repo: str, limit: int) -> list[int]:
    """
    Args:
        run_id: id of the current run.
        repo: ``owner/name``.
        limit: how many runs to return at most.

    Returns:
        The ids of the newest green or red runs of the same workflow for a push
        to main before the current one, newest first. A pull request from the
        branch main of a fork is listed under branch=main too.
    """
    workflow = _gh(
        ["api", f"repos/{repo}/actions/runs/{run_id}", "--jq", ".workflow_id"]
    ).strip()
    main_runs = f"repos/{repo}/actions/workflows/{workflow}/runs?branch=main&event=push"
    ended = [
        int(run)
        for status in ("success", "failure")
        for run in _gh(
            [
                "api",
                f"{main_runs}&status={status}&per_page={limit}",
                "--jq",
                ".workflow_runs[].id",
            ]
        ).split()
    ]
    newest = sorted(ended, reverse=True)[:limit]
    return [run for run in newest if run < int(run_id)]


def earlier_deploys(run_id: str, repo: str, limit: int) -> list[Deploy]:
    """
    Args:
        run_id: id of the current run.
        repo: ``owner/name``.
        limit: how many earlier runs to read at most.

    Returns:
        The deploy jobs of the main runs before the current one, newest run
        first. The list ends before the first run GitHub does not serve, so a
        gap never hides a newer failure behind an older proof.
    """
    found: list[Deploy] = []
    for run in finished_runs(run_id, repo, limit):
        try:
            jobs = earlier_jobs(str(run), repo)
        except subprocess.CalledProcessError:
            print(f"run {run} is not readable, no run before {run} counts this time")
            break
        found.extend(deploys(run, jobs))
    return found


def open_reports(
    repo: str, author: str, variants: dict[str, list[dict]]
) -> dict[int, tuple[str, list[tuple[int, Failure]]]]:
    """
    Args:
        repo: ``owner/name``.
        author: login of the account this program runs as.
        variants: the variants every role declares.

    Returns:
        Issue number -> what recorded_rows() reads, for every open report this
        program may settle.
    """
    reports = {}
    for issue in _listing(
        f"repos/{repo}/issues?labels={quote(_LABEL)}&state=open&per_page=100",
        ".[] | select(.pull_request == null) | {number, title, comments, "
        'state_reason, author: .user.login, body: (.body // "")}',
    ):
        try:
            reports[issue["number"]] = recorded_rows(issue, repo, author, variants)
        except ValueError as reason:
            print(f"#{issue['number']} stays open: {reason}")
        except subprocess.CalledProcessError:
            print(f"#{issue['number']} stays open: its comments are not readable")
    return reports


def settle(
    run_id: str, repo: str, author: str, limit: int, jobs: list[dict], dry_run: bool
) -> None:
    """
    Args:
        run_id: id of the current run.
        repo: ``owner/name``.
        author: login of the account this program runs as.
        limit: how many earlier runs may prove a row.
        jobs: the job list of the current run.
        dry_run: print what would close instead of closing it.
    """
    variants = get_variant_overrides_only()
    reports = open_reports(repo, author, variants)
    if not reports:
        return
    current = int(run_id)
    failed = failed_roles(jobs)
    seen = [
        *deploys(current, jobs),
        *earlier_deploys(run_id, repo, limit),
    ]
    for number, (role, recorded) in reports.items():
        rows = sorted({*recorded, *((current, row) for row in failed.get(role, []))})
        deployed = [deploy for deploy in seen if deploy.role == role]
        proofs, missing = judge(role, rows, len(variants[role]), deployed)
        if missing:
            print(f"#{number} {role} stays open, {len(proofs)} of {len(rows)} proven:")
            print("\n".join(missing))
            continue
        body = settled_body(role, proofs)
        if dry_run:
            print(f"#{number} {role} would close as completed with:\n{body}")
            continue
        try:
            _gh(
                [
                    "issue",
                    "close",
                    str(number),
                    "--repo",
                    repo,
                    "--reason",
                    "completed",
                    "--comment",
                    body,
                ]
            )
        except subprocess.CalledProcessError:
            print(f"#{number} {role} stays open: GitHub did not close it")
            continue
        print(f"closed #{number} for {role}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Report main role failures and settle the repaired ones."
    )
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument(
        "--author",
        required=True,
        help="Login of the account this program runs as; only its rows count",
    )
    parser.add_argument(
        "--history",
        required=True,
        type=int,
        choices=range(1, 101),
        metavar="1..100",
        help="How many earlier main runs may prove a row",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Read only: print what would be reported and closed",
    )
    args = parser.parse_args(argv)
    jobs = list_jobs(args.run_id, args.repo)
    roles = failed_roles(jobs)
    if args.dry_run:
        for role, rows in sorted(roles.items()):
            print(f"would report {role}:")
            print("\n".join(issue_row(role, row) for row in rows))
    else:
        report(args.run_id, args.repo, roles)
    settle(args.run_id, args.repo, args.author, args.history, jobs, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
