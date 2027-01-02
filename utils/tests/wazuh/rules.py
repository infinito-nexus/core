"""Let one Wazuh read what the applications of a CI run logged.

Usage::

    python3 -m utils.tests.wazuh.rules --url URL --lines DIR --ledger FILE \\
        --out DIR [--planned "APP ..."]

The indexer at URL gets the decoders, the rules, the monitors and the samples
of every role, then reads every ``*.json`` below ``--lines`` that
``utils.tests.wazuh.record`` wrote. ``--ledger`` is what earlier runs proved
and may be missing, ``--planned`` names the applications whose turn it was.
``--out`` gets the new ``ledger.json`` and the table of the proven tiers.

Fails when a sample or a recorded line is not read as it has to be, and when an
application no longer logs what an earlier run proved.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import UTC, datetime
from ipaddress import ip_network
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.cache.files import read_text
from utils.roles import lifecycle
from utils.roles.applications.wazuh.content import integration_of
from utils.roles.applications.wazuh.monitoring import WATCHER, read_roles
from utils.roles.applications.wazuh.rulebook import APPLICATION, entries_of
from utils.tests.wazuh import FOUND_BY, NOT_PROVEN, PROBE_REQUEST
from utils.tests.wazuh.manager import LOADER, ROLES_DIR, Manager, settings_of
from utils.tests.wazuh.proof import OLDEST, merged, overdue, table

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

READY_SECONDS = 600
VISITORS = ip_network("2001:db8::/32")
_FIELD = re.compile(r"\{\{ ([\w.]+) \}\}")


def field_of(fields: Mapping[str, Any], name: str) -> Any:
    value: Any = fields
    for part in name.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    return value


def row_of(record: Mapping[str, Any]) -> str:
    row = record["row"]
    return (
        f"{' '.join(record['tested'])}#{row['variant']} {row['mode']} {row['distro']}"
    )


def answers_of(roles_dir: Path) -> dict[str, list[str]]:
    """
    Args:
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        Per probe the titles of the shared rules that may find it.
    """
    titles = {
        entry.name: entry.title
        for entry in entries_of(roles_dir)
        if entry.role == WATCHER and not entry.counts
    }
    return {
        probe: [titles[name] for name in names] for probe, names in FOUND_BY.items()
    }


def titled(title: str, application: str) -> re.Pattern[str]:
    """
    Args:
        title: the title of a rule with the names of fields in it.
        application: an application.

    Returns:
        What the title of its finding about the application looks like.
    """
    parts = _FIELD.split(title)
    return re.compile(
        "".join(
            re.escape(part)
            if number % 2 == 0
            else re.escape(application)
            if part == APPLICATION
            else ".+"
            for number, part in enumerate(parts)
        )
    )


class Judge:
    """
    Args:
        manager: the Wazuh that holds the content of every role.
        shared: the integration that reads the lines of every application.
        copies: how many equal lines are enough for every monitor.
        clock: tells the time.
        answers: per probe the titles of the rules that may find it. Any
            other probe is one the monitors count.
    """

    def __init__(
        self,
        manager: Manager,
        shared: str,
        copies: int,
        clock: Callable[[], datetime],
        answers: Mapping[str, Iterable[str]],
    ) -> None:
        self.manager = manager
        self.shared = shared
        self.copies = copies
        self.clock = clock
        self.answers = answers
        self.errors: list[str] = []
        self.read: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
        self.counted: list[tuple[str, str, Mapping[str, Any], Mapping[str, Any]]] = []
        self.gaps: dict[tuple[str, str], Mapping[str, str]] = {}

    def take(self, record: Mapping[str, Any]) -> None:
        """
        Args:
            record: what ``utils.tests.wazuh.record`` wrote of one deploy.
        """
        for asked, why in record["silent"].items():
            print(f"{NOT_PROVEN}: {row_of(record)}: {asked}: {why}")
        for app in record["tested"]:
            if app != WATCHER and not record["apps"].get(app):
                print(f"{NOT_PROVEN}: {app}: no host raised a probe ({row_of(record)})")
        for app, probes in record["apps"].items():
            for probe, said in probes.items():
                if "line" in said:
                    self._look(app, probe, said["line"], record)
                elif "unread" in said or (app, probe) not in self.gaps:
                    self.gaps[app, probe] = said

    def _read(self, line: Mapping[str, Any]) -> dict[str, Any]:
        now = f"{self.clock():%Y-%m-%dT%H:%M:%SZ}"
        return self.manager.look({**line, "time": now}, self.shared)

    def _look(
        self, app: str, probe: str, line: Mapping[str, Any], record: Mapping[str, Any]
    ) -> None:
        name = f"{app}: {probe} ({row_of(record)})"
        seen = self._read(line)
        named = field_of(seen["fields"], APPLICATION)
        self.errors += [f"{name}: {error}" for error in seen["errors"]]
        if named != app:
            self.errors.append(f"{name}: {APPLICATION} is {named!r}")
        elif probe == PROBE_REQUEST:
            if seen["rules"]:
                self.errors.append(f"{name}: is no attack, but finds {seen['rules']}")
            else:
                self.read[app, probe].append(record)
        elif probe not in self.answers:
            self.counted.append((app, probe, line, record))
        elif any(
            titled(title, app).fullmatch(found)
            for title in self.answers[probe]
            for found in seen["rules"]
        ):
            self.read[app, probe].append(record)
        else:
            self.errors.append(
                f"{name}: Wazuh finds {seen['rules'] or 'nothing'} in the recorded line"
            )

    def _refused(self) -> list[bool]:
        """
        Returns:
            Per counted line whether a monitor finds it. Each one comes from a
            visitor of its own, so no line is found because of another.
        """
        if not self.counted:
            return []
        for number, (_, _, line, _) in enumerate(self.counted):
            fields = self._read(line)["fields"]
            if field_of(fields, LOADER.SOURCE):
                fields["source"]["address"] = str(VISITORS[number])
            self.manager.store(fields, self.copies)
        alerts = self.manager.alerts()
        return [
            bool(alerts.get((app, str(VISITORS[number]))))
            for number, (app, *_) in enumerate(self.counted)
        ]

    def conclude(self, ledger: Mapping[str, Any]) -> dict[str, Any]:
        """
        Args:
            ledger: what earlier runs proved.

        Returns:
            The probes this run proves, as the ledger holds them.
        """
        found = self._refused()
        for (app, probe, _, record), seen in zip(self.counted, found, strict=True):
            if seen:
                self.read[app, probe].append(record)
            else:
                self.errors.append(
                    f"{app}: {probe} ({row_of(record)}): "
                    "Wazuh finds nothing in the recorded line"
                )
        proven: dict[str, dict[str, Any]] = {}
        for (app, probe), records in self.read.items():
            for record in records:
                if record["passed"]:
                    proof = {"date": record["date"], "job": record["job"]}
                    proven.setdefault(app, {})[probe] = proof
        for (app, probe), said in self.gaps.items():
            if (app, probe) in self.read:
                continue
            why = next(iter(said.values()))
            before = ledger.get("probes", {}).get(app, {}).get(probe)
            if before and "unread" in said:
                self.errors.append(
                    f"{app}: {probe}: {why}; {before['job']} still proved it, so "
                    "the log format of the image changed"
                )
            else:
                print(f"{NOT_PROVEN}: {app}: {probe}: {why}")
        return proven


def live_proofs(records: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, str]]:
    """
    Args:
        records: what ``utils.tests.wazuh.record`` wrote.

    Returns:
        Per application a finding a deployed Wazuh indexed, with its job.
    """
    return {
        app: {"date": record["date"], "job": record["job"], "finding": title}
        for record in records
        if record["passed"]
        for app, title in (record["findings"] or {}).items()
    }


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="rules")
    parser.add_argument("--url", required=True)
    parser.add_argument("--lines", required=True, type=Path)
    parser.add_argument("--ledger", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--planned", default="")
    return parser.parse_args(argv)


def main(argv: Sequence[str]) -> int:
    """
    Args:
        argv: the arguments.

    Returns:
        1 when a line is read wrongly or no longer logged.
    """
    args = parse_args(argv)
    ledger = json.loads(read_text(str(args.ledger))) if args.ledger.is_file() else {}
    paths = sorted(args.lines.rglob("*.json"))
    records = [json.loads(read_text(str(path))) for path in paths]
    settings = settings_of(args.url)
    manager = Manager(settings, READY_SECONDS)
    manager.publish()
    print(f"the samples of {len(settings['integrations'])} integrations are read")
    today = datetime.now(UTC).date()
    judge = Judge(
        manager,
        integration_of(WATCHER, ROLES_DIR)["metadata"]["title"],
        max(
            one["count"]
            for held in settings["integrations"]
            for one in held["monitors"]
        ),
        lambda: datetime.now(UTC),
        answers_of(ROLES_DIR),
    )
    for record in records:
        judge.take(record)
    run = {
        "probes": judge.conclude(ledger),
        "live": live_proofs(records),
        "tried": dict.fromkeys(args.planned.split(), today.isoformat()),
    }
    if not records:
        print(f"{NOT_PROVEN}: no deploy of this run recorded a line")
    result = merged(ledger, run)
    for app, last in overdue(result, today).items():
        print(
            f"{NOT_PROVEN}: {app}: a deployed Wazuh found something of it on {last}, "
            f"more than {OLDEST.days} days ago"
        )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "ledger.json").write_text(json.dumps(result, indent=2, sort_keys=True))
    (args.out / "proven-tiers.md").write_text(
        table(read_roles(ROLES_DIR), result, lifecycle.tested_lifecycles(), ROLES_DIR)
    )
    for error in judge.errors:
        print(f"::error::{error}")
    print(f"{len(records)} deploys read, {len(judge.errors)} lines are wrong")
    return 1 if judge.errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
