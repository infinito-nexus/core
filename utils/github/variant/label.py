"""One deploy job's title and artifact name: how they are built and read back."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple

from utils.github.variant.migration import MIGRATION_GLYPH_WORDS
from utils.github.variant.parts import PART_GLYPH_WORDS
from utils.github.variant.pools import (
    ARCHITECTURES,
    DISTROS,
    ENGINES,
    FILESYSTEMS,
    MODES,
)
from utils.github.variant.topology import TOPOLOGIES
from utils.networks.reachability import CLEARNET, NODE_MODES
from utils.roles.display import VARIANT_SEPARATOR
from utils.symbol_glossary import to_emoji, to_word

if TYPE_CHECKING:
    from collections.abc import Sequence

LOCAL_GLYPH = to_emoji("test_host")

_AXIS_GLYPHS = (
    "".join(
        to_emoji(word)
        for word in (*NODE_MODES, "vpn", "direct", "priority", "instructions")
    )
    + LOCAL_GLYPH
)


def _alternation(words: Sequence[str]) -> str:
    """A regex alternation over the glyphs of *words*."""
    return "|".join(re.escape(to_emoji(word)) for word in words)


LABEL_RE = re.compile(
    r"^.*(?P<mode>" + _alternation(MODES) + r")️?"
    r"(?:(?P<network>"
    + _alternation(tuple(NODE_MODES))
    + r")|"
    + re.escape(LOCAL_GLYPH)
    + r")?️?"
    r"(?P<vpn>" + re.escape(to_emoji("vpn")) + r")?️?"
    r"(?:" + re.escape(to_emoji("direct")) + r")?️?"
    r"(?P<distro>" + _alternation(DISTROS) + r")?️?"
    r"(?P<filesystem>" + _alternation(FILESYSTEMS) + r")?️?"
    r"(?P<architecture>" + _alternation(ARCHITECTURES) + r")?️?"
    r"(?P<topology>" + _alternation(TOPOLOGIES) + r")?️?"
    r"(?P<engine>" + _alternation(ENGINES) + r")?️?"
    r"(?P<migration>" + _alternation(tuple(MIGRATION_GLYPH_WORDS)) + r")?️?"
    r"(?P<part>" + _alternation(tuple(PART_GLYPH_WORDS)) + r")?️?"
    r"[" + re.escape(_AXIS_GLYPHS) + r"️\s]*"
    r"(?P<name>.+?)"
    r"(?:" + re.escape(VARIANT_SEPARATOR) + r"(?P<variant>[0-9,]+))?"
    r"[" + re.escape(_AXIS_GLYPHS) + r"️\s]*$"
)
"""The leading ``.*`` is greedy on purpose: it anchors on the LAST mode glyph.
A reusable-workflow caller path can carry a mode glyph of its own (``z / 💻
Host / 💻 sys-front-proxy``), and matching the first one would swallow the
caller name into the role."""


class Label(NamedTuple):
    """One deploy job title, taken apart."""

    mode: str
    name: str
    variant: str
    network: str = CLEARNET
    distro: str = ""
    filesystem: str = ""
    architecture: str = ""
    vpn: bool = False
    db_topology: str = ""
    engine: str = ""
    migration: bool = False
    part: str = ""


def parse_label(name: str) -> Label | None:
    """Take a deploy job title apart.

    The inverse of what :func:`assign` builds, kept next to it so the two
    cannot drift: consumers that hand-rolled their own regex over raw role
    ids silently matched nothing once job titles carried display names, and
    every failure went unreported.

    Args:
        name: the job title, with or without a reusable-workflow caller path
            in front of it.

    Returns:
        ``None`` when the title carries no deploy row. ``name`` is the display
        name, returned unresolved -- callers decode it through
        ``utils.roles.display``, which is what knows the role tree. A title
        without a network glyph (host rows) reads as ``clearnet``.
        ``network``, ``vpn``, ``distro``, ``filesystem`` and ``architecture``
        matter because a priority role runs the same mode and variant several
        times over, and only the glyphs tell those jobs apart -- a retrigger
        built from the title alone would otherwise replay a different
        combination than the one that failed. ``migration`` reads the
        upgrade glyph; the fresh glyph and a title without either read as
        ``False``. ``part`` names which of the jobs of one swarm row
        the title belongs to (:mod:`utils.github.variant.parts`), empty for
        a whole row.
    """
    match = LABEL_RE.match(name.strip())
    if match is None:
        return None
    glyph = match.group("network")
    migration = match.group("migration")
    return Label(
        to_word(match.group("mode")),
        match.group("name").strip(),
        match.group("variant") or "",
        to_word(glyph) if glyph else CLEARNET,
        to_word(match.group("distro") or ""),
        to_word(match.group("filesystem") or ""),
        to_word(match.group("architecture") or ""),
        match.group("vpn") is not None,
        to_word(match.group("topology") or ""),
        to_word(match.group("engine") or ""),
        bool(migration) and MIGRATION_GLYPH_WORDS[to_word(migration)],
        PART_GLYPH_WORDS.get(to_word(match.group("part") or ""), ""),
    )


def artifact_slug(
    mode: str,
    app: str,
    variant: str,
    network: str,
    distro: str = "",
    filesystem: str = "",
    architecture: str = "",
    vpn: bool = False,
    migration: bool = False,
    part: str = "",
    db_topology: str = "",
) -> str:
    """What identifies one deploy job's artifacts.

    Built here rather than as a workflow expression so the matrix entry and
    every consumer read the same string: a priority role runs the same mode
    and variant once per network mode, and two jobs uploading under one name
    is an artifact conflict, not an overwrite. The distro and filesystem are
    in it for the same reason -- a selection may name one row on two distros
    (``role#0%debian role#0%fedora``), and those are two deploys of one mode,
    variant and network mode. The part keeps the jobs of one swarm
    row apart (:mod:`utils.github.variant.parts`).
    """
    shards = (
        variant,
        "" if network == CLEARNET else network,
        "vpn" if vpn else "",
        distro,
        filesystem,
        architecture,
        db_topology,
        "migration" if migration else "",
        part,
    )
    return f"{mode}-{app}" + "".join(f"-{shard}" for shard in shards if shard)
