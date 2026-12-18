from __future__ import annotations

from typing import TYPE_CHECKING

from utils.cache.evict import SWEPT, atime_fallback

if TYPE_CHECKING:
    from collections.abc import Mapping

    from utils.cache.evict import Settings, Usage


def status(
    settings: Settings, measured: Mapping[str, Usage]
) -> list[dict[str, object]]:
    """Args:
        settings: the caches with their paths and caps.
        measured: the usage of every cache.

    Returns:
        One JSON-ready object per cache.
    """
    rows: list[dict[str, object]] = []
    for cache in settings.caches:
        usage = measured[cache.name]
        swept = cache.name in SWEPT and cache.path is not None
        rows.append(
            {
                "name": cache.name,
                "path": str(cache.path) if cache.path else None,
                "used_bytes": usage.used,
                "cap_bytes": cache.cap,
                "headroom_bytes": cache.cap - usage.used
                if usage.used is not None
                else None,
                "cap_variable": cache.cap_key,
                "atime_fallback": atime_fallback(cache.path) if swept else False,
                "complete": usage.complete,
            }
        )
    return rows
