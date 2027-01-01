"""Single source of truth mapping short words to display emojis, and back.

Every emoji used as a STRUCTURED marker across the project (complexity-matrix
columns, lifecycle stages, deploy modes, boolean/state cells) is defined here
exactly once, so a glyph means the same thing everywhere it appears. Emojis are
unique: the module fails to import if two words share a glyph.

Look up with :func:`to_emoji` (word -> emoji) and :func:`to_word` (emoji ->
canonical word); both pass unknown input through unchanged.
"""

from __future__ import annotations

SYMBOLS: dict[str, str] = {
    "enabled": "✅",
    "disabled": "❌",
    "skip": "⏭️",
    "priority": "⭐",
    "instructions": "📖",
    "distros": "🐧",
    "arch": "🏹",
    "debian": "🌀",
    "ubuntu": "🟠",
    "fedora": "🎩",
    "centos": "🟣",
    "filesystem": "🗄️",
    "zfs": "🦓",
    "btrfs": "🦋",
    "ext4": "🐘",
    "architectures": "🏗️",
    "amd64": "🖥️",
    "arm64": "🦾",
    "unavailable": "➖",
    "integrated": "🧩",
    "role_dependency": "⚙️",
    "compose": "🐳",
    "swarm": "🐝",
    "kubernetes": "🛞",
    "tor": "🧅",
    "clearnet": "🌐",
    "multi": "🌈",
    "vpn": "🚇",
    "direct": "🛣️",
    "upgrade": "🪜",
    "fresh": "🆕",
    "first_job": "🥇",
    "second_job": "🥈",
    "third_job": "🥉",
    "fourth_job": "🏅",
    "fifth_job": "🏆",
    "sixth_job": "🎀",
    "origin": "🛫",
    "destination": "🛬",
    "vulnerability_engine": "🔬",
    "trivy": "🔺",
    "grype": "🍇",
    "osv": "🐙",
    "stack": "🥞",
    "ha": "🔱",
    "standalone": "☝️",
    "host": "💻",
    "row": "🔢",
    "id": "🆔",
    "name": "📛",
    "in_main": "🌳",
    "lifecycle": "🌱",
    "variant": "🎯",
    "variants": "🔀",
    "batch": "#️⃣",
    "mode": "🚀",
    "test_compose": "🐋",
    "test_swarm": "🍯",
    "test_kubernetes": "🚢",
    "test_host": "🏠",
    "embeds_direct": "⏩",
    "embeds": "📥",
    "consumers_direct": "⏪",
    "consumers": "📤",
    "weight": "📊",
    "random": "🎲",
    "dna": "🧬",
    "clone": "🐑",
    "siblings": "👯",
    "covered_by": "🔰",
    "redundant": "✂️",
    "planned": "🧭",
    "pre-alpha": "🧪",
    "alpha": "🐣",
    "beta": "🌿",
    "rc": "🚦",
    "stable": "🟢",
    "deprecated": "🚫",
    "eol": "🪦",
}

_BY_EMOJI: dict[str, str] = {emoji: word for word, emoji in SYMBOLS.items()}
if len(_BY_EMOJI) != len(SYMBOLS):
    raise ValueError("symbol_glossary: every emoji MUST be unique across words")


def to_emoji(word: str) -> str:
    """Return the emoji mapped to *word*, or *word* itself when unmapped."""
    return SYMBOLS.get(word, word)


def to_word(emoji: str) -> str:
    """Return the canonical word for *emoji*, or *emoji* itself when unmapped."""
    return _BY_EMOJI.get(emoji, emoji)


def keycap(number: int) -> str:
    """Return *number* spelled in keycap emojis, one keycap per digit."""
    return "".join(
        f"{digit}\N{VARIATION SELECTOR-16}\N{COMBINING ENCLOSING KEYCAP}"
        for digit in str(number)
    )
