#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
from typing import TYPE_CHECKING, Any, NamedTuple

from utils.cache.files import read_text
from utils.security.pipeline import pipeline

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence


class Lifecycle(NamedTuple):
    """
    Args:
        key: maps the title of an open issue to the title its image is filed
            under now; issues sharing a key close as duplicates of the oldest,
            which takes the key as its title.
        stamp: renders the body an issue is filed with from its text, e.g.
            with a hidden sighting marker the comparison of bodies ignores.
        seen: ``(report, title) -> bool``, whether the report sighted the
            image of an issue it holds no rows for, so its stamp is renewed.
        stale: ``(title, issue) -> str | None``, the comment an issue the
            report neither sighted nor covers closes with; ``None`` keeps it.
        merge: ``(kept, duplicate) -> body``, the body the oldest issue of a
            key carries once a duplicate closes, e.g. with the newer
            sighting of the two, so ``stale`` judges the key as a whole.
    """

    key: Callable[[str], str]
    stamp: Callable[[str], str]
    seen: Callable[[Mapping[str, Any], str], bool]
    stale: Callable[[str, Mapping[str, Any]], str | None]
    merge: Callable[[Mapping[str, Any], Mapping[str, Any]], str]


class Tracker(NamedTuple):
    """
    Args:
        label: the one label that owns this family of vulnerability issues,
            carried by every issue of the family; a sync lists,
            updates and closes only issues of this label.
        color: the label colour.
        description: the label description.
        source: renders the line under the head line from the first row.
        artifact: where the rows the body leaves out are kept.
        gone: the comment an issue closes with.
        covers: ``(report, title) -> bool``, whether the report speaks for
            the issue of that title, so its absence may close it.
        lifecycle: re-keys, stamps and ages the open issues; ``None`` files
            every title as it is and closes only what ``covers`` speaks for.
    """

    label: str
    color: str
    description: str
    source: Callable[[Mapping[str, Any]], str]
    artifact: str
    gone: str
    covers: Callable[[Mapping[str, Any], str], bool]
    lifecycle: Lifecycle | None


LABEL = "🔓 vulnerability"
LABEL_COLOR = "B60205"
LABEL_DESCRIPTION = "A pinned image carries a CVE at the scan threshold"


def mirror_origin(row: Mapping[str, Any]) -> str:
    return f"Mirror: `{row['mirror']}@{row['digest']}`"


MIRROR = Tracker(
    label=LABEL,
    color=LABEL_COLOR,
    description=LABEL_DESCRIPTION,
    source=mirror_origin,
    artifact="the `vulnerability-findings` artifact of the scan run",
    gone="No engine reports a CVE at the threshold for this image any more.",
    covers=lambda report, _title: not report["errors"],
    lifecycle=None,
)
ISSUE_LIMIT = "1000"
GH_TIMEOUT_SECONDS = 120
GH_DOWNLOAD_TIMEOUT_SECONDS = 900
GH_FAILURES = (subprocess.CalledProcessError, subprocess.TimeoutExpired)
COLUMNS = (
    "id",
    "severity",
    "engine",
    "role",
    "service",
    "package",
    "installed",
    "fixed",
    "suppressed_until",
)
BODY_LIMIT = 60000


def title(row: Mapping[str, Any]) -> str:
    """Return the stable issue title of one image."""
    return f"🛡️ {row['image']}"


def grouped(rows: Iterable[Mapping[str, Any]]) -> dict[str, list[Mapping[str, Any]]]:
    """Group the report rows by issue title."""
    groups: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        groups.setdefault(title(row), []).append(row)
    return groups


def severity_counts(rows: Iterable[Mapping[str, Any]]) -> str:
    """Return the distinct CVE count per severity, e.g. ``CRITICAL 7, HIGH 42``."""
    cves: dict[str, set[str]] = {}
    for row in rows:
        cves.setdefault(row["severity"], set()).add(row["id"])
    order = pipeline().SEVERITIES
    ranked = sorted(
        cves,
        key=lambda s: (order.index(s) if s in order else len(order), s),
    )
    return ", ".join(f"{severity} {len(cves[severity])}" for severity in ranked)


def body(rows: Sequence[Mapping[str, Any]], tracker: Tracker) -> str:
    """Render the issue body of one image, unsuppressed and CRITICAL rows first.

    A suppressed CVE stays listed with its ``suppressed_until`` day, so the
    issue remains open while the suppression runs. The head line ends in
    :func:`severity_counts`. The table stops before the body would exceed
    ``BODY_LIMIT`` and names how many rows it left out.
    """
    first = rows[0]
    cves = {row["id"] for row in rows}
    suppressed = {row["id"] for row in rows if row["suppressed_until"]}
    head = [
        (
            f"`{first['image']}` carries {len(cves)} CVE(s) at the scan threshold, "
            f"{len(suppressed)} of them suppressed: {severity_counts(rows)}."
        ),
        "",
        tracker.source(first),
        "",
        "| " + " | ".join(COLUMNS) + " |",
        "|" + "---|" * len(COLUMNS),
    ]
    tail = [
        "",
        (
            "Suppress a CVE in the owning role's `meta/services.yml` under "
            "`<service>.security.suppressions`, see "
            "`docs/contributing/actions/testing/suppression.md`."
        ),
    ]
    table = [
        "| " + " | ".join(str(row[column] or "-") for column in COLUMNS) + " |"
        for row in sorted(
            rows,
            key=lambda r: (
                r["suppressed_until"] is not None,
                r["severity"] != "CRITICAL",
                *(str(r[c]) for c in COLUMNS),
            ),
        )
    ]
    budget = BODY_LIMIT - len("\n".join(head + tail)) - 200
    shown = []
    for line in table:
        budget -= len(line) + 1
        if budget < 0:
            break
        shown.append(line)
    hidden = len(table) - len(shown)
    if hidden:
        shown += [
            "",
            f"{hidden} more row(s) are in {tracker.artifact}.",
        ]
    return "\n".join(head + shown + tail)


def sync(
    report: Mapping[str, Any],
    repo: str,
    gh: Callable[[Sequence[str]], str],
    tracker: Tracker,
) -> list[str]:
    """
    Args:
        report: ``findings`` (the rows) and ``errors``, plus whatever
            ``tracker.covers`` reads.
        repo: ``owner/name``.
        gh: runs ``gh`` with the given arguments and returns its stdout.
        tracker: the issue family; only issues of its label are touched.

    Returns:
        What was done to open, update and close one issue per image, one
        line per issue action; a ``failed`` line for a
        ``gh`` call that failed, while the other issues still run. At most
        one open issue per image survives, the others close as duplicates
        after the survivor took the body ``lifecycle.merge`` gives it.
        An image whose CVE table changed gets a comment listing its
        unresolved CVEs and an updated body; an unchanged table leaves the
        issue alone, unless only its stamp changed, which renews the body
        without a comment. An issue without rows is only closed when
        ``tracker.covers`` says the report speaks for it, so an image that
        failed to scan or was not scanned keeps its issue open, or when the
        tracker's lifecycle calls it stale.
    """
    life = tracker.lifecycle
    gh(
        [
            "label",
            "create",
            tracker.label,
            "--repo",
            repo,
            "--color",
            tracker.color,
            "--description",
            tracker.description,
            "--force",
        ]
    )
    issues = json.loads(
        gh(
            [
                "issue",
                "list",
                "--repo",
                repo,
                "--label",
                tracker.label,
                "--state",
                "open",
                "--json",
                "number,title,body,updatedAt",
                "--limit",
                ISSUE_LIMIT,
            ]
        )
    )
    actions = []
    existing: dict[str, Mapping[str, Any]] = {}
    for issue in sorted(issues, key=lambda issue: issue["number"]):
        name = life.key(issue["title"]) if life else issue["title"]
        kept = existing.setdefault(name, issue)
        if kept is not issue:
            merged = life.merge(kept, issue) if life else kept.get("body") or ""
            if normalized(merged) != normalized(kept.get("body") or ""):
                number = str(kept["number"])
                edit = ["issue", "edit", number, "--repo", repo, "--body", merged]
                actions.append(attempt(gh, edit, f"merged #{number} {name}"))
                kept = existing[name] = {**kept, "body": merged}
            args = [
                "issue",
                "close",
                str(issue["number"]),
                "--repo",
                repo,
                "--comment",
                f"Duplicate of #{kept['number']}: one issue per image.",
            ]
            actions.append(
                attempt(
                    gh, args, f"closed duplicate #{issue['number']} {issue['title']}"
                )
            )
    for name, issue in sorted(existing.items()):
        if issue["title"] != name:
            number = str(issue["number"])
            args = ["issue", "edit", number, "--repo", repo, "--title", name]
            actions.append(attempt(gh, args, f"retitled #{number} {name}"))
    groups = grouped(report["findings"])
    for name, rows in sorted(groups.items()):
        text = body(rows, tracker)
        filed = life.stamp(text) if life else text
        issue = existing.get(name)
        if issue is None:
            args = [
                "issue",
                "create",
                "--repo",
                repo,
                "--title",
                name,
                "--label",
                tracker.label,
                "--body",
                filed,
            ]
            actions.append(attempt(gh, args, f"opened {name}"))
            continue
        number = str(issue["number"])
        old = issue.get("body") or ""
        if content(old) == content(text):
            if normalized(old) == normalized(filed):
                actions.append(f"unchanged #{number} {name}")
            else:
                edit = ["issue", "edit", number, "--repo", repo, "--body", filed]
                actions.append(attempt(gh, edit, f"seen #{number} {name}"))
            continue
        comment = [
            "issue",
            "comment",
            number,
            "--repo",
            repo,
            "--body",
            f"Still unresolved:\n\n{text}",
        ]
        actions.append(attempt(gh, comment, f"commented #{number} {name}"))
        edit = ["issue", "edit", number, "--repo", repo, "--body", filed]
        actions.append(attempt(gh, edit, f"updated #{number} {name}"))
    for name, issue in sorted(existing.items()):
        if name in groups:
            continue
        number = str(issue["number"])
        if tracker.covers(report, name):
            args = ["issue", "close", number, "--repo", repo, "--comment", tracker.gone]
            actions.append(attempt(gh, args, f"closed #{number} {name}"))
        elif life is None:
            continue
        elif life.seen(report, name):
            old = issue.get("body") or ""
            filed = life.stamp(content(old))
            if normalized(old) != normalized(filed):
                edit = ["issue", "edit", number, "--repo", repo, "--body", filed]
                actions.append(attempt(gh, edit, f"seen #{number} {name}"))
        elif (why := life.stale(name, issue)) is not None:
            args = ["issue", "close", number, "--repo", repo, "--comment", why]
            actions.append(attempt(gh, args, f"expired #{number} {name}"))
    return actions


def normalized(text: str) -> str:
    return "\n".join(
        line.rstrip() for line in text.replace("\r\n", "\n").strip().splitlines()
    )


def content(text: str) -> str:
    """
    Returns:
        :func:`normalized` *text* without its hidden ``<!-- -->`` lines.
    """
    return "\n".join(
        line for line in normalized(text).splitlines() if not hidden(line.strip())
    ).strip()


def hidden(line: str) -> bool:
    return len(line) >= 7 and line.startswith("<!--") and line.endswith("-->")


def attempt(gh: Callable[[Sequence[str]], str], args: Sequence[str], done: str) -> str:
    try:
        gh(args)
    except GH_FAILURES as exc:
        return f"failed {done}: {exc}"
    return done


def run_gh(args: Sequence[str]) -> str:
    """
    Args:
        args: the ``gh`` arguments.

    Returns:
        The stdout of ``gh``.
    """
    bulk = list(args[:2]) == ["run", "download"]
    return subprocess.run(
        ["gh", *args],
        capture_output=True,
        text=True,
        check=True,
        timeout=GH_DOWNLOAD_TIMEOUT_SECONDS if bulk else GH_TIMEOUT_SECONDS,
    ).stdout


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Mirror the make test-security report into GitHub issues."
    )
    parser.add_argument("--report", required=True, help="The make test-security report")
    parser.add_argument("--repo", required=True, help="owner/name")
    args = parser.parse_args(argv)
    report = json.loads(read_text(args.report))
    lines = sync(report, args.repo, run_gh, MIRROR)
    for line in lines:
        print(line)
    return 1 if any(line.startswith("failed ") for line in lines) else 0


if __name__ == "__main__":
    raise SystemExit(main())
