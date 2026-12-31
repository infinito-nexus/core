"""Keep the mirrors of ``meta/mirrors/`` official, fresh and fast."""

from __future__ import annotations

import concurrent.futures
import email.utils
import http.client
import json
import time
from datetime import timedelta
from typing import TYPE_CHECKING

from utils.mirrors import Mirror

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

    Get = Callable[..., bytes]

REGISTRY = "https://api.launchpad.net/devel/ubuntu/archive_mirrors?ws.size=75"
UBUNTU_SUITE = "noble"
STALE_AFTER = timedelta(hours=24)
SLOWEST_SHARE = 0.25
SAMPLE = {"Range": "bytes=0-524287"}
WORKERS = 8
UNREADABLE = (OSError, ValueError, http.client.HTTPException)


def official(get: Get) -> Iterator[dict]:
    """
    Args:
        get: reads a URL.

    Returns:
        Every enabled official mirror in Launchpad's registry.
    """
    url = REGISTRY
    while url:
        page = json.loads(get(url))
        for entry in page["entries"]:
            if entry["enabled"] and entry["status"] == "Official":
                yield entry
        url = page.get("next_collection_link")


def released(body: bytes) -> float:
    """
    Args:
        body: an ``InRelease`` file.

    Returns:
        The time its archive was published.

    Raises:
        ValueError: it names none.
    """
    for line in body.decode("utf-8", "replace").splitlines():
        if line.startswith("Date: "):
            return email.utils.parsedate_to_datetime(line[6:].strip()).timestamp()
    raise ValueError("this InRelease names no date")


def release_url(mirror: str) -> str:
    return f"{mirror.rstrip('/')}/dists/{UBUNTU_SUITE}-updates/InRelease"


def bytes_per_second(mirror: str, newest: float, get: Get) -> float:
    """
    Args:
        mirror: base URL of the mirror.
        newest: the time the archive of Ubuntu was published.
        get: reads a URL.

    Returns:
        Its speed, 0 for a mirror that is stale or does not answer.
    """
    try:
        if newest - released(get(release_url(mirror))) > STALE_AFTER.total_seconds():
            return 0
        start = time.monotonic()
        size = len(get(f"{mirror.rstrip('/')}/ls-lR.gz", SAMPLE))
        return size / (time.monotonic() - start)
    except UNREADABLE:
        return 0


def _candidates(entries: Iterable[dict], path: str) -> dict[str, list[str]]:
    by_country: dict[str, list[str]] = {}
    for entry in entries:
        url = entry["http_base_url"]
        if url and url.endswith("/ubuntu-ports/") == path.endswith("/ubuntu-ports/"):
            by_country.setdefault(entry["country_link"][-2:], []).append(url)
    return by_country


def _chosen(mirror: Mirror, candidates: list[str], speed: Callable) -> Mirror:
    if not candidates:
        return mirror
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        measured = dict(zip(candidates, pool.map(speed, candidates), strict=True))
    fastest = max(measured, key=measured.__getitem__)
    enough = SLOWEST_SHARE * measured[fastest]
    if not enough or (mirror.url in measured and measured[mirror.url] >= enough):
        return mirror
    return Mirror(fastest, mirror.country)


def refreshed(mirrors: list[Mirror], entries: Iterable[dict], get: Get) -> list[Mirror]:
    """
    Args:
        mirrors: one list, the archive of Ubuntu itself first.
        entries: the official mirrors.
        get: reads a URL.

    Returns:
        The list with every line on a mirror that is official, fresh and
        fast. A line keeps its mirror when no other one of its country is.
    """
    archive, *others = mirrors
    newest = released(get(release_url(archive.url)))
    candidates = _candidates(entries, archive.url)
    return [
        archive,
        *(
            _chosen(
                mirror,
                candidates.get(mirror.country, []),
                lambda url: bytes_per_second(url, newest, get),
            )
            for mirror in others
        ),
    ]
