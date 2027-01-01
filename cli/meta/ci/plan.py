"""Render the plan of one CI sweep: every candidate row, and where it lands.

Usage:
  python -m cli.meta.ci.plan [--distros "debian"] [--filesystem "zfs"]
      [--architectures "arm64"]
      [--whitelist "..."] [--priority "..."] [--modes auto]
      [--lifecycles "..."] [--sweep N] [--cli]

The plan runs the same pipeline the deploy jobs discover through
(``cli.meta.ci.matrix``), so what the table shows and what CI deploys cannot
diverge. One row per ``role#variant`` candidate in global query order, with
the batch it falls into, as the keycap its job name leads with, and the axes
it was assigned.

Status per row: ⭐ a priority row, ✅ deployed by this sweep, ❌ beyond the
sweep's budget (raise ``--offset`` to reach it), ⭐❌ a priority row the budget
did not reach — ``--offset`` indexes the regular line only, so this one needs a
shorter priority line or a run of its own, ✂️ cut as redundant coverage —
a clone or a row an earlier one already embeds, which no sweep deploys.
``--cli`` renders fixed-width terminal tables instead of Markdown.

📖 marks the row that replays the role's README instructions after its deploy,
and names the mode the replay runs in -- which is the guide's own, not the
row's (:mod:`utils.roles.guide`).

🆔 numbers the rows of this table, 1..n, and 🔰 names the 🆔 of the earlier row
that already embeds this one -- empty when nothing does. A row with a 🔰 is
redundant coverage: whatever it would prove, the row it points at proves first. 🐑 marks the other reason a row is cut: it
shares its service set with an earlier role, which stands in for it.

🥇, 🥈, 🥉, 🏅, 🏆 and 🎀 behind the upgrade glyph are the jobs one long swarm row runs as
(:mod:`utils.github.variant.parts`).

A selected role outside the run's lifecycles has no row; a ``not deployed``
line below the table names it with its stage (:mod:`cli.meta.ci.stages`). A
role that needs more storage than a runner offers keeps its row and is named
in a line of its own (:mod:`cli.meta.ci.storage`).
"""

from __future__ import annotations

import argparse
import os
import sys

from cli.meta.ci import matrix, query, slots, stages, storage
from cli.meta.roles.applications.complexity.render import _dwidth
from utils.github.variant import (
    axes,
    baseline,
    instructions,
    migration,
    network,
    parts,
    pools,
    vpn,
)
from utils.roles.display import display_names
from utils.symbol_glossary import keycap, to_emoji

_STAR = to_emoji("priority")
_OK = to_emoji("enabled")
_OFF = to_emoji("disabled")
_CUT = to_emoji("redundant")

_COLUMNS = (
    "id",
    "batch",
    "name",
    "variant",
    "mode",
    "distro",
    "filesystem",
    "architecture",
    "network",
    "vpn",
    "migration",
    "origin",
    "destination",
    "triggered",
    "covered_by",
    "instructions",
    "clone",
)
_GLYPH = {
    "triggered": "enabled",
    "distro": "distros",
    "architecture": "architectures",
    "network": "multi",
    "migration": "upgrade",
}
_HEADERS = tuple(
    f"{to_emoji(_GLYPH.get(key, key))} {key.replace('_', ' ').capitalize()}"
    for key in _COLUMNS
)

LINE_BREAK = "<br>"

HEAD = "HEAD"


def _versions_cells(entry: dict[str, str]) -> tuple[str, str]:
    """Returns:
    the origin and destination cells of a migration row: the baseline tag
    and ``HEAD``, each followed by one ``name version`` line per migrated
    dependency; empty on a fresh row.
    """
    if entry["migration"] != "true":
        return "", ""
    migrated = baseline.parse_versions(entry.get("dependencies", ""))
    origin = [entry["baseline"]] + [
        f"{name} {before or '-'}" for name, before, _ in migrated
    ]
    destination = [HEAD] + [f"{name} {after}" for name, _, after in migrated]
    return LINE_BREAK.join(origin), LINE_BREAK.join(destination)


def _key(entry: dict[str, str]) -> tuple[str, ...]:
    """What identifies one deploy row: every axis it was assigned.

    A priority role runs every combination of its variant, and a selection can
    ask for one variant on two distros, so app+variant alone matches several
    rows and would report the first one's chunk for all of them -- including
    for rows the budget never reaches, which the table would then mark as
    deployed.
    """
    return (
        entry["apps"],
        entry["variant"],
        entry["mode"],
        entry["network"],
        entry["vpn"],
        entry["migration"],
        entry["part"],
        entry["distro"],
        entry["filesystem"],
        entry["architecture"],
    )


def _chunk_of(entry: dict[str, str], plan: list[list[dict[str, str]]]) -> int | None:
    """Index of the chunk *entry* landed in, or ``None`` when this sweep
    leaves it to the next one."""
    key = _key(entry)
    for index, chunk in enumerate(plan):
        if any(_key(row) == key for row in chunk):
            return index
    return None


def cells(
    entries: list[dict[str, str]],
    plan: list[list[dict[str, str]]],
) -> list[tuple[str, ...]]:
    rows = []
    positions: dict[str, str] = {}
    for counter, entry in enumerate(entries, start=1):
        positions.setdefault(entry.get("id", ""), str(counter))
    for counter, entry in enumerate(entries, start=1):
        chunk = _chunk_of(entry, plan)
        if instructions.redundant(entry, positions):
            status, where = _CUT, ""
        elif chunk is None:
            status = f"{_STAR}{_OFF}" if entry["priority"] == "true" else _OFF
            where = ""
        else:
            status = _STAR if entry["priority"] == "true" else _OK
            where = keycap(chunk)
        covered = entry.get("covered", "0")
        origin, destination = _versions_cells(entry)
        rows.append(
            (
                str(counter),
                where,
                entry["apps"],
                entry["variant"],
                to_emoji(entry["mode"]),
                to_emoji(entry["distro"]),
                to_emoji(entry["filesystem"]),
                to_emoji(entry["architecture"]),
                to_emoji(entry["network"]),
                to_emoji("vpn" if entry["vpn"] == "true" else "direct"),
                migration.migration_glyph(entry["migration"] == "true")
                + parts.part_glyph(entry["part"]),
                origin,
                destination,
                status,
                positions.get(covered, covered) if covered not in ("", "0") else "",
                to_emoji(entry["instructions"]) if entry["instructions"] else "",
                to_emoji("clone") if entry.get("clone") == "true" else "",
            )
        )
    return rows


def _title(plan: list[list[dict[str, str]]], sweep: int) -> str:
    sizes = ", ".join(str(len(chunk)) for chunk in plan) or "-"
    return (
        f"sweep {sweep} · chunk size {slots.chunk_size()} "
        f"· {len(plan)} chunk(s) [{sizes}] · budget {slots.available()}"
    )


def render_markdown(title: str, rows: list[tuple[str, ...]]) -> str:
    lines = [
        "## Plan 🗺️",
        "",
        f"### {title}",
        "",
        "| " + " | ".join(_HEADERS) + " |",
        "|" + "---|" * len(_HEADERS),
    ]
    lines += ["| " + " | ".join(cell) + " |" for cell in rows]
    return "\n".join(lines)


def _pad(value: str, width: int) -> str:
    return value + " " * max(width - _dwidth(value), 0)


def _physical(row: tuple[str, ...]) -> list[tuple[str, ...]]:
    split = [value.split(LINE_BREAK) for value in row]
    height = max(len(lines) for lines in split)
    return [
        tuple(lines[index] if index < len(lines) else "" for lines in split)
        for index in range(height)
    ]


def render_cli(title: str, rows: list[tuple[str, ...]]) -> str:
    lines = [line for row in rows for line in _physical(row)]
    widths = [
        max([_dwidth(header), *(_dwidth(line[i]) for line in lines)])
        for i, header in enumerate(_HEADERS)
    ]
    header = "  ".join(_pad(h, w) for h, w in zip(_HEADERS, widths, strict=True))
    rule = "  ".join("-" * w for w in widths)
    body = [
        "  ".join(_pad(value, w) for value, w in zip(line, widths, strict=True))
        for line in lines
    ]
    return "\n".join([title, header, rule, *body])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render the plan of one CI sweep.")
    parser.add_argument("--distros", default="")
    parser.add_argument("--whitelist", default="")
    parser.add_argument("--priority", default="")
    parser.add_argument("--modes", default=query.ALL_MODES)
    parser.add_argument("--lifecycles", default="")
    parser.add_argument("--sweep", type=int, default=None)
    parser.add_argument("--network", default=None)
    parser.add_argument("--vpn", default=None)
    parser.add_argument("--migration", default=None)
    parser.add_argument("--filesystem", default="")
    parser.add_argument("--architectures", default="")
    parser.add_argument("--offset", default=None)
    parser.add_argument("--cli", action="store_true")
    args = parser.parse_args(argv)

    codec = display_names()
    if args.lifecycles.strip():
        os.environ["INFINITO_LIFECYCLES"] = args.lifecycles

    sweep = axes.resolve_sweep() if args.sweep is None else args.sweep
    entries = matrix.entries_of(
        modes=query.resolve_modes(args.modes),
        whitelist=codec.decode_list(args.whitelist),
        priority=codec.decode_list(args.priority),
        lifecycles=args.lifecycles,
        sweep=sweep,
        network_input=network.resolve_network_input(args.network),
        vpn_mode=vpn.resolve_vpn_mode(args.vpn),
        distros=pools.resolve_distros(args.distros),
        filesystems=pools.resolve_filesystems(args.filesystem),
        architectures=pools.resolve_architectures(args.architectures),
        migration_mode=migration.resolve_migration_mode(args.migration),
    )
    plan = matrix.chunks_of(entries, matrix.resolve_offset(args.offset))
    rows = cells(entries, plan)

    render = render_cli if args.cli else render_markdown
    print(render(_title(plan, sweep), rows))
    dropped = stages.dropped(f"{args.priority} {args.whitelist}", args.lifecycles)
    if dropped:
        print(f"\n{stages.report(dropped, args.lifecycles)}")
    above = storage.above(entry["apps"] for entry in entries)
    if above:
        print(f"\n{storage.report(above)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
