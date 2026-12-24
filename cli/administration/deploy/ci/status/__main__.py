"""Per-role deploy status of a CI run, one column per deploy mode."""

from __future__ import annotations

import argparse
import sys

from cli.administration.deploy.ci import gh, runs

_COLUMNS = (*runs.MODES, "total")


def _build_rows(
    statuses: dict[str, dict[str, str]], urls: dict[str, dict[str, str]]
) -> list[tuple[str, ...]]:
    rows = []
    for app, modes in sorted(statuses.items()):
        url = urls.get(app, {})
        rows.append(
            (
                app,
                *(runs.cell(modes.get(mode, "missing")) for mode in runs.MODES),
                runs.cell(runs.total_state(modes)),
                " ".join(url[mode] for mode in runs.MODES if mode in url),
            )
        )
    return rows


def _render_table(rows: list[tuple[str, ...]]) -> str:
    """Align the columns; a state emoji fills two terminal cells, hence ``- 1``."""
    if not rows:
        return ""
    name_w = max(len("role"), max(len(r[0]) for r in rows))
    lines = [
        "  ".join((f"{'role':<{name_w}}", *_COLUMNS, "run")),
        "  ".join(("-" * name_w, *("-" * len(title) for title in _COLUMNS), "---")),
    ]
    for app, *cells, run in rows:
        padded = (
            f"{cell:^{len(title) - 1}}"
            for cell, title in zip(cells, _COLUMNS, strict=True)
        )
        lines.append("  ".join((f"{app:<{name_w}}", *padded, run)))
    return "\n".join(lines)


def _render_string(rows: list[tuple[str, ...]]) -> str:
    return "\n".join(" ".join(row) for row in rows)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="infinito administration deploy ci status",
        description=(
            "Show every role's deploy result per mode (compose is called "
            "'docker') from a CI run, plus an aggregated 'total' column (green "
            "when every mode that ran is green; a mode the role skips is N/A)."
        ),
    )
    p.add_argument(
        "--url",
        default=None,
        help=(
            "GitHub Actions run URL to read. Default: the most recent run on "
            "the current branch that has deploy jobs."
        ),
    )
    p.add_argument(
        "--failed",
        nargs="?",
        const="total",
        default=None,
        choices=("compose", *_COLUMNS),
        help=(
            "Show only roles that were not green. Optional scope: 'total' "
            "(default; failed in any mode) or one mode; 'compose' and 'docker' "
            "are the same."
        ),
    )
    p.add_argument(
        "--format",
        choices=("table", "string"),
        default="table",
        help="Output format. 'table' (default) is aligned; 'string' is the same "
        "columns, whitespace-separated and without titles.",
    )
    args = p.parse_args(argv)

    if args.url:
        jobs = runs.fetch_jobs(
            gh.run_id_from_url(args.url), repo=gh.slug_from_url(args.url)
        )
        source = args.url
    else:
        branch = gh.current_branch()
        repo = gh.resolve_repo()
        run = runs.find_last_deploy_run(branch, repo=repo)
        if run is None:
            print(
                f"No CI run with deploy jobs found on {repo}@{branch}.",
                file=sys.stderr,
            )
            return 1
        jobs = run["_jobs"]
        source = run["url"]

    statuses = runs.parse_role_statuses(jobs)
    if not statuses:
        print("No deploy jobs in that run.", file=sys.stderr)
        return 1

    if args.failed is not None:
        scope = "docker" if args.failed == "compose" else args.failed
        keep = set(runs.failed_roles(statuses, scope))
        statuses = {app: modes for app, modes in statuses.items() if app in keep}
        if not statuses:
            print(f"No roles failed ({args.failed}).", file=sys.stderr)
            return 0

    rows = _build_rows(statuses, runs.parse_role_urls(jobs))
    rendered = _render_table(rows) if args.format == "table" else _render_string(rows)
    print(rendered)
    if args.format == "table":
        print(f"\nsource: {source}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
