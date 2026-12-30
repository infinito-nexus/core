"""Mirror the hlth-runtime findings of a main run's deploys into GitHub issues."""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import functools
import json
import os
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cli.contributing.security.issues.__main__ import (
    GH_FAILURES,
    content,
    run_gh,
    sync,
    title,
)
from cli.contributing.security.issues.__main__ import (
    pinned as pinned_titles,
)
from cli.contributing.security.issues.tracker import Lifecycle, Tracker
from cli.meta.ci.pins import HOST, Pins, host_image, pins, upstream
from utils import PROJECT_ROOT
from utils.roles.entity.apps import apps_for_entity
from utils.security.engine import ROLE

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

STALE_DAYS = 7
SEEN = "<!-- last-seen: {day} -->"
SEEN_LINE = re.compile(r"<!-- last-seen: (?P<day>\d{4}-\d{2}-\d{2}) -->")
HEAD = title({"image": ""})
ARTIFACTS = "rescue-diagnostics-*"
MIRROR_PREFIX_ENV = "INFINITO_GHCR_MIRROR_PREFIX"
UNMANAGED = "unmanaged container "
FINDING = re.compile(
    r"(?:❌|⚠️?|ℹ️?) (?P<engine>\S+) (?P<kind>container|host) (?P<scope>.+?): "
    r"(?P<id>\S+) (?P<severity>[A-Z]+) (?P<package>.+) (?P<installed>\S+) "
    r"\((?:fixed in (?P<fixed>[^)]+)|no fix)\)(?: at .+?)?"
    r"(?: suppressed until (?P<until>\d{4}-\d{2}-\d{2}))?$"
)
EVENT_MARK = '{"event": "hlth_runtime.'
EVENT = re.compile(r"\{\"event\": \"hlth_runtime\.(?:target|summary)\".*$")


def runtime_origin(row: Mapping[str, Any]) -> str:
    bases = " or ".join(f"`{base}`" for base in row.get("base") or ())
    built = f", built from {bases}" if bases else ""
    return f"Runtime: `{row['runtime']}`{built}"


RUNTIME = Tracker(
    label="🔥 vulnerability-runtime",
    color="D93F0B",
    description="hlth-runtime reports a CVE at the threshold on a main deploy",
    source=runtime_origin,
    artifact="the `rescue-diagnostics-*` artifacts of the main run",
    gone="No main deploy that scanned this target reports a CVE at the threshold any more.",
    covers=lambda report, title: title in report["scanned"],
    live=lambda report: (
        {*report["present"], *pinned_titles(report)} if report["complete"] else None
    ),
    lifecycle=None,
)


@functools.cache
def roles_of(stack: str) -> str | None:
    """Return the roles of a compose project or swarm stack, comma-joined."""
    return ",".join(apps_for_entity(stack, roles_dir=PROJECT_ROOT / "roles")) or None


def row(found: re.Match, distro: str, prefix: str, pinned: Pins) -> dict[str, Any]:
    """Return one finding line as an issue row."""
    engine = found["engine"]
    if found["kind"] == "host":
        image = runtime = host_image(distro)
        role, service = ROLE, engine
    else:
        scope = found["scope"]
        if scope.startswith(UNMANAGED):
            role, service, label = None, None, scope.removeprefix(UNMANAGED)
        else:
            owner, label = scope.split(" ", 1)
            stack, service = owner.split("/", 1)
            role = roles_of(stack)
        image, runtime = upstream(label, prefix, pinned), label.split("@", 1)[0]
    return {
        "engine": engine,
        "role": role,
        "service": service,
        "image": image,
        "runtime": runtime,
        "base": pinned.bases.get(image) or None,
        "id": found["id"],
        "severity": found["severity"],
        "package": found["package"],
        "installed": found["installed"],
        "fixed": found["fixed"] or "",
        "suppressed_until": found["until"],
    }


def target_image(event: dict[str, Any], distro: str, prefix: str, pinned: Pins) -> str:
    """Return the image field of the target one ``hlth_runtime.target`` event names."""
    if event["kind"] == "host":
        return host_image(distro)
    return upstream(event["image"].rsplit("@", 1)[0], prefix, pinned)


def journals(artifact: Path) -> Iterator[tuple[str, Path]]:
    """Yield ``(distro, journal)`` for every journal one artifact holds."""
    for path in sorted(artifact.rglob("*journal.txt")):
        parts = path.relative_to(artifact).parts
        if len(parts) > 1 and (
            path.name == "journal.txt" or path.name.endswith(".journal.txt")
        ):
            yield parts[0], path


def read_journal(
    path: Path, distro: str, prefix: str, pinned: Pins
) -> tuple[list[dict[str, Any]], set[str], int, bool]:
    """Read the hlth-runtime lines of one journal.

    Returns:
        ``(rows, titles, errors, summarized)``: one row per finding line,
        the issue title of every target an event names, the engine errors
        the summary events count plus every event line that does not parse
        plus one for target events no summary event follows, and whether
        the journal holds a summary event.
    """
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    failed = 0
    summarized = False
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            text = line.rstrip("\n")
            if "(fixed in " in text or "(no fix)" in text:
                found = FINDING.search(text)
                if found is not None:
                    rows.append(row(found, distro, prefix, pinned))
                    continue
            event = EVENT.search(text) if EVENT_MARK in text else None
            if event is None:
                continue
            try:
                data = json.loads(event.group(0))
            except json.JSONDecodeError:
                failed += 1
                continue
            if data["event"] == "hlth_runtime.summary":
                failed += data["errors"]
                summarized = True
            else:
                seen.add(title({"image": target_image(data, distro, prefix, pinned)}))
    if seen and not summarized:
        failed += 1
    return rows, seen, failed, summarized


def collect(root: Path, prefix: str, pinned: Pins) -> dict[str, Any]:
    """
    Args:
        root: holds one directory per downloaded artifact.
        prefix: the GHCR mirror prefix.
        pinned: the images the roles pin.

    Returns:
        One issue report of every rescue artifact below *root*.
        ``findings``: one row per distinct finding; ``errors``: one line per
        journal whose check runs reported engine errors, an unreadable
        event or targets without a summary, and one per artifact without a
        summary; ``scanned``: the issue titles of every target a journal
        without such an error scanned, the only issues an absent finding
        may close; ``present``: the issue titles of every target any
        journal named, the issues the run sighted; ``complete``: whether
        every artifact holds a journal with a summary and no journal naming
        targets without one, so no deploy of the run stopped before its
        scan; ``pinned``: every image a role pins or builds.
    """
    rows: dict[tuple, dict[str, Any]] = {}
    scanned: set[str] = set()
    blocked: set[str] = set()
    errors: list[str] = []
    unscanned: list[str] = []
    for artifact in sorted(path for path in root.iterdir() if path.is_dir()):
        summaries = 0
        unfinished = False
        for distro, path in journals(artifact):
            found, seen, failed, summarized = read_journal(path, distro, prefix, pinned)
            rows.update((tuple(sorted(item.items())), item) for item in found)
            (blocked if failed else scanned).update(seen)
            summaries += summarized
            unfinished = unfinished or (bool(seen) and not summarized)
            if failed:
                errors.append(f"{path.relative_to(root)}: {failed} engine error(s)")
        if not summaries:
            unscanned.append(f"{artifact.name}: no journal with a hlth-runtime summary")
        elif unfinished:
            unscanned.append(
                f"{artifact.name}: a journal names targets without a hlth-runtime summary"
            )
    findings = [rows[key] for key in sorted(rows, key=str)]
    return {
        "findings": findings,
        "errors": [*errors, *unscanned],
        "scanned": sorted(scanned - blocked),
        "present": sorted(scanned | blocked | {title(item) for item in findings}),
        "complete": not unscanned,
        "pinned": sorted({*pinned.sources, *pinned.bases}),
    }


def last_seen(issue: Mapping[str, Any]) -> dt.date:
    """
    Returns:
        The day the last-seen marker of *issue* names, else its last update.
    """
    found = SEEN_LINE.search(issue.get("body") or "")
    if found is not None:
        return dt.date.fromisoformat(found["day"])
    return dt.datetime.fromisoformat(issue["updatedAt"]).date()


def marked(text: str, day: dt.date) -> str:
    """
    Returns:
        *text* with the last-seen marker of *day*.
    """
    return f"{text}\n\n{SEEN.format(day=day.isoformat())}"


def lifecycle(prefix: str, pinned: Pins, day: dt.date) -> Lifecycle:
    """
    Args:
        prefix: the GHCR mirror prefix.
        pinned: the images the roles pin.
        day: the day of the run; a body filed or sighted carries it as its
            last-seen marker.

    Returns:
        A lifecycle that files a legacy title under the key :func:`upstream`
        gives its image, hands the newer last-seen day of a closing
        duplicate to the issue it duplicates, and closes an issue no deploy
        sighted for
        ``STALE_DAYS`` days unless a role still pins or builds its image or
        it names a host, so a run that deployed only a part of the roles or
        distros closes nothing it merely skipped.
    """

    def merge(kept: Mapping[str, Any], duplicate: Mapping[str, Any]) -> str:
        old = kept.get("body") or ""
        newer = last_seen(duplicate)
        return old if newer <= last_seen(kept) else marked(content(old), newer)

    def key(name: str) -> str:
        if not name.startswith(HEAD):
            return name
        return title({"image": upstream(name.removeprefix(HEAD), prefix, pinned)})

    def stale(name: str, issue: Mapping[str, Any]) -> str | None:
        last = last_seen(issue)
        image = name.removeprefix(HEAD)
        if (
            (day - last).days < STALE_DAYS
            or pinned.current(image)
            or image.startswith(HOST)
        ):
            return None
        return (
            f"No main deploy has reported `{image}` since {last}, {STALE_DAYS} "
            "days or more, and no role pins or builds it any more. "
            "A new sighting files a new issue."
        )

    return Lifecycle(
        key=key,
        stamp=lambda text: marked(text, day),
        seen=lambda report, name: name in report["present"],
        stale=stale,
        merge=merge,
    )


def tracker(prefix: str, pinned: Pins, day: dt.date) -> Tracker:
    """
    Returns:
        The runtime tracker with the :func:`lifecycle` of *day*.
    """
    return RUNTIME._replace(lifecycle=lifecycle(prefix, pinned, day))


def report(
    *,
    run_id: str,
    repo: str,
    ref: str,
    dest: Path,
    prefix: str,
    pinned: Pins,
    day: dt.date,
    gh: Callable[[Sequence[str]], str],
) -> list[str]:
    """
    Args:
        run_id: the workflow run whose deploys are reported.
        repo: ``owner/name``.
        ref: the ref the run built; anything but the repository's default
            branch files nothing.
        dest: where the rescue artifacts are downloaded.
        prefix: the GHCR mirror prefix.
        pinned: the images the roles pin; the issue of a pinned image never
            closes as superseded, even when this run deployed no role that
            runs it.
        day: the day of the run.
        gh: runs ``gh`` with the given arguments and returns its stdout.

    Returns:
        What the sync of the run's runtime vulnerability issues did, one
        line per action; a ``failed`` line when the default branch or the
        download could not be read, which then syncs nothing.
    """
    try:
        default = gh(["api", f"repos/{repo}", "--jq", ".default_branch"]).strip()
    except GH_FAILURES as exc:
        return [f"failed resolving the default branch of {repo}: {exc}"]
    if ref != f"refs/heads/{default}":
        return [
            f"skipped: {ref} is not the default branch {default}, no issue is filed"
        ]
    try:
        gh(
            [
                "run",
                "download",
                run_id,
                "--repo",
                repo,
                "--pattern",
                ARTIFACTS,
                "-D",
                str(dest),
            ]
        )
    except GH_FAILURES as exc:
        return [f"failed downloading the {ARTIFACTS} artifacts of {run_id}: {exc}"]
    found = collect(dest, prefix, pinned)
    errors = [f"error {line}" for line in found["errors"]]
    return [*errors, *sync(found, repo, gh, tracker(prefix, pinned, day))]


def backlog(
    *,
    repo: str,
    prefix: str,
    pinned: Pins,
    day: dt.date,
    gh: Callable[[Sequence[str]], str],
) -> list[str]:
    """
    Args:
        repo: ``owner/name``.
        prefix: the GHCR mirror prefix.
        pinned: the images the roles pin.
        day: the day the ages are measured on.
        gh: runs ``gh`` with the given arguments and returns its stdout.

    Returns:
        What re-keying and expiring the open runtime issues once did, one
        line per issue action, as :func:`sync` reports it for a run that
        sighted and covered nothing and supersedes nothing.
    """
    empty = {
        "findings": [],
        "errors": [],
        "scanned": [],
        "present": [],
        "complete": False,
    }
    return sync(empty, repo, gh, tracker(prefix, pinned, day))


def readonly(gh: Callable[[Sequence[str]], str]) -> Callable[[Sequence[str]], str]:
    """
    Returns:
        *gh* for ``issue list`` and a no-op for every other call.
    """
    return lambda args: gh(args) if list(args[:2]) == ["issue", "list"] else ""


def counts(lines: Sequence[str]) -> list[str]:
    """
    Returns:
        One ``<action>: <count>`` line per action kind of *lines*.
    """
    kinds = collections.Counter(line.split(" #", 1)[0] for line in lines)
    return [f"{kind}: {kinds[kind]}" for kind in sorted(kinds)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Mirror the hlth-runtime findings of a main run into GitHub issues."
    )
    parser.add_argument("--run-id")
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--ref", help="The ref the run built")
    parser.add_argument("--dir", help="Download directory")
    parser.add_argument(
        "--backlog",
        action="store_true",
        help="Re-key and expire the open issues once, without a run",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="With --backlog: list the issues, print the action counts, write nothing",
    )
    args = parser.parse_args(argv)
    if not args.backlog and (args.dry_run or None in (args.run_id, args.ref, args.dir)):
        parser.error("a run needs --run-id, --ref and --dir; --dry-run needs --backlog")
    prefix = os.environ[MIRROR_PREFIX_ENV]
    pinned = pins(PROJECT_ROOT / "roles")
    day = dt.datetime.now(dt.UTC).date()
    if args.backlog:
        gh = readonly(run_gh) if args.dry_run else run_gh
        lines = backlog(repo=args.repo, prefix=prefix, pinned=pinned, day=day, gh=gh)
    else:
        lines = report(
            run_id=args.run_id,
            repo=args.repo,
            ref=args.ref,
            dest=Path(args.dir),
            prefix=prefix,
            pinned=pinned,
            day=day,
            gh=run_gh,
        )
    for line in counts(lines) if args.dry_run else lines:
        print(line)
    return 1 if any(line.startswith("failed ") for line in lines) else 0


if __name__ == "__main__":
    sys.exit(main())
