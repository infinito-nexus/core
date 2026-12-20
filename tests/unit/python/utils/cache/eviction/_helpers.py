from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import time
from typing import TYPE_CHECKING

from utils.cache import evict
from utils.cache.evict import CACHES, Cache, Context, Settings, Usage, measure

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from typing import TextIO

    from utils.cache.eviction.units import Unit

DAY = 86400
NOW = time.time()
CHUNK = 64 * 1024
IDLE_DAYS = 30
AMPLE = 10**15
FREE = 10**18


def _file(path: Path, days_ago: float) -> Path:
    """
    Args:
        path: the file to write with CHUNK bytes.
        days_ago: how many days ago it was last accessed and modified.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(os.urandom(CHUNK))
    stamp = NOW - days_ago * DAY
    os.utime(path, (stamp, stamp))
    return path


def _size(*paths: Path) -> int:
    return sum(
        measure(path).used if path.is_dir() else os.lstat(path).st_blocks * 512
        for path in paths
    )


def _settings(root: Path, shared_cap: int, models_cap: int, floor: int) -> Settings:
    """
    Args:
        root: the temporary cache base.
        shared_cap: the cap over all shared folders.
        models_cap: the cap of the models folder.
        floor: the disk floor.
    """
    caps = {"shared": shared_cap, "models": models_cap}
    caches = tuple(
        Cache(
            name=spec.name,
            path=root / spec.name if spec.path_key else None,
            cap_key=spec.cap_key,
            cap=caps.get(spec.name, 0),
        )
        for spec in CACHES
    )
    return Settings(caches=caches, idle_seconds=IDLE_DAYS * DAY, floor=floor)


def _measured(settings: Settings) -> dict[str, Usage]:
    return evict.usages(settings, Usage(used=0, complete=True))


def _context(
    tools: bool | None,
    nexus: object,
    declared: frozenset[str] | None,
    owners: Callable[[list[Unit]], list[Unit]],
    out: TextIO,
) -> Context:
    """Args:
        tools: what the tools probe answers for the models folder.
        nexus: the Nexus store the eviction opens, None when it does not answer.
        declared: the artefact digests a role still declares, None when unknown.
        owners: removes denied units as their owners and returns those left.
        out: where the report goes.

    Returns:
        The context of a run at NOW.
    """
    return Context(
        now=NOW,
        out=out,
        tools=lambda _models: tools,
        nexus=lambda: nexus,
        declared=lambda: declared,
        owners=owners,
    )


def _run(
    settings: Settings,
    free: int,
    tools: bool | None,
    nexus: object,
    declared: frozenset[str] | None = frozenset(),
) -> tuple[int, str]:
    """Args:
        settings: the caches under test.
        free: the free bytes the floor check sees.
        tools: what the tools probe answers for the models folder.
        nexus: the Nexus store the eviction opens, None when it does not answer.
        declared: the artefact digests a role still declares, None when unknown.

    Returns:
        The exit code and the report; a unit the caller may not remove stays.
    """
    out = io.StringIO()
    context = _context(tools, nexus, declared, list, out)
    code = evict.evict(settings, _measured(settings), free, context)
    return code, out.getvalue()


def _npm_bucket(
    cacache: Path, key: str, content: Path | None, days_ago: float
) -> tuple[Path, Path]:
    """Args:
        cacache: the npm `_cacache` directory.
        key: the cache key the bucket indexes.
        content: an existing content file to reference, None to write a new one.
        days_ago: the access age of the bucket and of a newly written content file.

    Returns:
        The bucket file and the content file it references.
    """
    if content is None:
        payload = os.urandom(CHUNK)
        digest = hashlib.sha512(payload).digest()
        hexdigest = digest.hex()
        content = (
            cacache
            / "content-v2"
            / "sha512"
            / hexdigest[:2]
            / hexdigest[2:4]
            / hexdigest[4:]
        )
        content.parent.mkdir(parents=True, exist_ok=True)
        content.write_bytes(payload)
        stamp = NOW - days_ago * DAY
        os.utime(content, (stamp, stamp))
    hexdigest = "".join(content.relative_to(cacache / "content-v2" / "sha512").parts)
    integrity = "sha512-" + base64.b64encode(bytes.fromhex(hexdigest)).decode()
    entry = json.dumps({"key": key, "integrity": integrity, "time": 0, "size": CHUNK})
    bucket_hash = hashlib.sha256(key.encode()).hexdigest()
    bucket = cacache / "index-v5" / bucket_hash[:2] / bucket_hash[2:4] / bucket_hash[4:]
    bucket.parent.mkdir(parents=True, exist_ok=True)
    bucket.write_text(f"{hashlib.sha1(entry.encode()).hexdigest()}\t{entry}\n")  # noqa: S324 - fixture mimics the sha1 line checksum of npm cacache index buckets, no security use
    stamp = NOW - days_ago * DAY
    os.utime(bucket, (stamp, stamp))
    return bucket, content
