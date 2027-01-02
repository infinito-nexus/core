"""INFINITO_APT_UBUNTU_MIRRORS, INFINITO_APT_UBUNTU_PORTS_MIRRORS and INFINITO_DNF_FEDORA_MIRRORS."""

from __future__ import annotations

from typing import TYPE_CHECKING

from utils.mirrors import KEPT_BY_HAND, LISTS, mirrors_of

if TYPE_CHECKING:
    from utils.env.context import BuildContext, EnvBuilder

KEYS = (
    "INFINITO_APT_UBUNTU_MIRRORS",
    "INFINITO_APT_UBUNTU_PORTS_MIRRORS",
    "INFINITO_DNF_FEDORA_MIRRORS",
)


def apply(eb: EnvBuilder, _ctx: BuildContext) -> None:
    for key in KEYS:
        eb.set(
            key,
            " ".join(mirrors_of(key)),
            comment=f"Package mirrors of the images in fallback order, from {(LISTS | KEPT_BY_HAND)[key]}.",
        )
