from __future__ import annotations

import gzip
import http.client
import io
import lzma
import tarfile
import urllib.parse
import zlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

ARCH_MIRRORS = (
    "https://geo.mirror.pkgbuild.com",
    "https://fastly.mirror.pkgbuild.com",
    "https://mirror.rackspace.com/archlinux",
)
_ARCH_REPOS = ("core", "extra", "multilib")

Names = tuple[set[str] | None, str]


def first_serving(mirrors: tuple[str, ...], read: Callable[[str], Names]) -> Names:
    """
    Args:
        mirrors: base URLs in fallback order.
        read: reads one whole mirror, giving its names or None with the failure.

    Returns:
        The names and the mirror read, or None with every mirror's failure.
    """
    failures: list[str] = []
    for mirror in mirrors:
        names, detail = read(mirror)
        if names is not None:
            return names, detail
        failures.append(detail)
    return None, "; ".join(failures)


def _desc_names(desc: str) -> set[str]:
    names: set[str] = set()
    section = ""
    for line in desc.splitlines():
        if line.startswith("%") and line.endswith("%"):
            section = line
        elif line and section in ("%NAME%", "%PROVIDES%"):
            names.add(line.split("=")[0].split("<")[0].strip())
    return names


_GZIP_MAGIC = b"\x1f\x8b"
_XZ_MAGIC = b"\xfd7zXZ\x00"
_XZ_STREAM_PADDING = b"\x00"
_TAR_END = bytes(1024)


def _complete_tar(body: bytes) -> bytes:
    """
    Args:
        body: a repo database as served, gzip, xz or plain tar; an xz stream
            may carry stream padding behind it.

    Returns:
        The tar bytes, after the compressed stream proved complete; raises on
        a stream cut short.
    """
    if body.startswith(_GZIP_MAGIC):
        return gzip.decompress(body)
    if body.startswith(_XZ_MAGIC):
        return lzma.decompress(body.rstrip(_XZ_STREAM_PADDING))
    return body


def _tar_desc_names(raw: bytes) -> set[str]:
    """
    Args:
        raw: an uncompressed repo database.

    Returns:
        The names of every desc member; raises tarfile.ReadError when the
        archive lacks its end-of-archive blocks, so a tar cut at a member
        boundary never passes as a short index.
    """
    names: set[str] = set()
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        for member in archive:
            handle = (
                archive.extractfile(member) if member.name.endswith("/desc") else None
            )
            if handle is not None:
                names |= _desc_names(handle.read().decode("utf-8", "replace"))
        if raw[archive.offset : archive.offset + len(_TAR_END)] != _TAR_END:
            raise tarfile.ReadError("archive ends before its end-of-archive blocks")
    return names


def read_arch_mirror(mirror: str, get: Callable[[str], tuple[int, bytes]]) -> Names:
    """
    Args:
        mirror: base URL the repo paths hang off.
        get: fetches a URL, giving its HTTP status and body.

    Returns:
        The package and provided names across all repos with the mirror read,
        or None with the first database that failed.
    """
    host = urllib.parse.urlsplit(mirror).hostname
    names: set[str] = set()
    for repo in _ARCH_REPOS:
        url = f"{mirror}/{repo}/os/x86_64/{repo}.db"
        try:
            status, body = get(url)
        except (OSError, http.client.HTTPException) as exc:
            return None, f"{host}: {exc}"
        if status != 200:
            return None, f"{host} returned HTTP {status} for {url}"
        try:
            names |= _tar_desc_names(_complete_tar(body))
        except (tarfile.TarError, EOFError, OSError, zlib.error, lzma.LZMAError) as exc:
            return None, f"{host}: {exc} for {url}"
    return names, f"{host} core+extra+multilib"
