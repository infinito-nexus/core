"""Read the Ubuntu mirrors of ``meta/mirrors/`` with the standard library alone."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, NamedTuple

from utils.cache.files import PROJECT_ROOT, read_text

if TYPE_CHECKING:
    from pathlib import Path

UBUNTU = "INFINITO_APT_UBUNTU_MIRRORS"
UBUNTU_PORTS = "INFINITO_APT_UBUNTU_PORTS_MIRRORS"
LISTS = {
    UBUNTU: "meta/mirrors/ubuntu.txt",
    UBUNTU_PORTS: "meta/mirrors/ubuntu-ports.txt",
}


class Mirror(NamedTuple):
    url: str
    country: str


def listed(path: Path) -> list[Mirror]:
    """
    Args:
        path: one list of ``meta/mirrors/``.

    Returns:
        Its mirrors in the order of the file.
    """
    found = [line.split() for line in read_text(path).splitlines() if line.strip()]
    return [Mirror(url, "".join(country)) for url, *country in found]


def mirrors_of(key: str) -> list[str]:
    """
    Args:
        key: a key of ``LISTS``.

    Returns:
        The mirrors the environment names under *key*, else the listed ones.
    """
    named = os.environ.get(key, "").split()
    return named or [mirror.url for mirror in listed(PROJECT_ROOT / LISTS[key])]
