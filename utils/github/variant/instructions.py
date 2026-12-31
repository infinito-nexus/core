"""Which matrix entry replays its role's README instructions.

The replay used to be a job of its own, picking one random role per run. It
rides on a deploy row instead, marked with ``instructions`` (the mode the
replay runs in). The job title says nothing about it: the row is an ordinary
deploy of its variant, and the guide host is one more service that variant
pulls in.

Which row carries it is declared, not computed: the role's ``meta/variants.yml``
switches the ``docs`` service on in exactly one variant, and the deploy pulls
the guide host in through that service edge. This module only reads that
declaration back out and turns it into matrix entries.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from utils.roles.guide import declares_guide, guide_deployable

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence
    from typing import Any


def redundant(entry: Mapping[str, str], present: Collection[str] | None = None) -> bool:
    """Whether the sweep drops this row as coverage an earlier row already has.

    Args:
        entry: a matrix entry; a priority row or one an explicit variant token
            pinned (``pinned``) is never redundant.
        present: the discovery ids of the sweep's regular entries; the priority
            line numbers its rows in a query of its own. A coverer outside it
            proves nothing in this run, so its ``covered`` mark no longer counts;
            ``None`` trusts the mark.
    """
    if entry["priority"] == "true" or entry.get("pinned") == "true":
        return False
    covered = entry["covered"] != "0" and (
        present is None or entry["covered"] in present
    )
    return entry["clone"] == "true" or covered


def _carries_guide(
    app: str,
    variant: str,
    variants_per_app: Mapping[str, Sequence[Mapping[str, Any]]] | None,
) -> bool:
    """Whether *app*'s *variant* switches the guide host on."""
    variants = (variants_per_app or {}).get(app) or []
    if not variant.isdigit() or int(variant) >= len(variants):
        return False
    return declares_guide((variants[int(variant)] or {}).get("services") or {})


def mark(
    entries: list[dict[str, str]],
    variants_per_app: Mapping[str, Sequence[Mapping[str, Any]]] | None,
) -> list[dict[str, str]]:
    """Hand one entry per role the replay.

    Only the first entry of the chosen variant: a priority row runs every mode
    and network mode it offers, and replaying the same README block in each of
    them proves nothing the first replay did not.

    The row has to run in the guide's own mode. The replay is a second deploy
    on the same runner, so hanging it on a swarm row would ask that runner to
    bring a compose stack up beside a swarm one.
    """
    marked: set[str] = set()
    for entry in entries:
        app = entry["apps"]
        if app in marked or redundant(entry):
            continue
        mode = guide_deployable(app)
        if not mode or entry["mode"] != mode:
            continue
        if not _carries_guide(app, entry["variant"], variants_per_app):
            continue
        entry["instructions"] = mode
        marked.add(app)
    return entries


def one_per_deploy(entries: list[dict[str, str]]) -> list[dict[str, str]]:
    """Collapse entries that describe the same deployment, keeping the first.

    Two selection tokens can pin different axes of one row -- ``role#0%debian``
    and ``role#0/zfs`` -- and each leaves the other's axis to the rotation. When
    the rotation lands on exactly that value, both tokens resolve to the same
    deploy. That is one job, not two: they would carry one artifact name, and
    ``actions/upload-artifact`` rejects the second upload rather than merging
    it. The artifact slug is the identity because it is precisely what
    distinguishes one deploy job's output from another's.

    ``enforce_filesystem`` is OR-ed rather than taken from the survivor: the
    token that pinned the kind may be the one collapsing into a token that did
    not, and dropping its demand would let the deploy fall back to a filesystem
    the operator explicitly named against.
    """
    kept: dict[str, dict[str, str]] = {}
    for entry in entries:
        first = kept.setdefault(entry["artifact"], entry)
        if entry["enforce_filesystem"] == "true":
            first["enforce_filesystem"] = "true"
    return list(kept.values())
