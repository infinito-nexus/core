from __future__ import annotations

from utils.docker.mirror import mirror_image
from utils.docker.registry import (
    cache_read,
    cache_write,
    fetch_blob,
    fetch_manifest,
    manifest_digest,
    probe_order,
)

_UNKNOWN_PLATFORM = "unknown"
_IMPLIED_VARIANT = {"amd64": "v1", "arm": "v7", "arm64": "v8"}


def _variant_suffix(spec: dict, architecture: str) -> str:
    found = spec.get("variant")
    if not found or found == _IMPLIED_VARIANT.get(architecture):
        return ""
    return f"/{found}"


def _platforms_at(image: str, reference: str, *, variant: bool) -> set[str] | None:
    doc = fetch_manifest(image, reference)
    if doc is None:
        return None
    manifests = doc.get("manifests")
    if isinstance(manifests, list) and manifests:
        found = set()
        for entry in manifests:
            if not isinstance(entry, dict):
                continue
            platform = entry.get("platform") or {}
            os_name, architecture = platform.get("os"), platform.get("architecture")
            if not os_name or not architecture or os_name == _UNKNOWN_PLATFORM:
                continue
            suffix = _variant_suffix(platform, architecture) if variant else ""
            found.add(f"{os_name}/{architecture}{suffix}")
        return found or None
    config_digest = (doc.get("config") or {}).get("digest")
    if not isinstance(config_digest, str) or not config_digest:
        return None
    blob = fetch_blob(image, config_digest)
    if blob is None:
        return None
    os_name, architecture = blob.get("os"), blob.get("architecture")
    if not os_name or not architecture:
        return None
    suffix = _variant_suffix(blob, architecture) if variant else ""
    return {f"{os_name}/{architecture}{suffix}"}


def manifest_platforms(image: str, reference: str) -> set[str] | None:
    """Return the ``os/architecture`` set ``image:reference`` publishes.

    Args:
        image: image name, with or without registry host.
        reference: tag or digest.

    Returns:
        Every platform of a multi-platform index, or the single platform of a
        one-platform manifest, read from its config blob. ``None`` when the
        answer is indeterminate: an unresolvable name, a network error, an
        auth wall, a rate limit, or a body that names no platform at all. A
        caller must not read ``None`` as "publishes nothing".

    Attestation entries are left out: BuildKit records them in the index under
    the platform ``unknown/unknown``, and counting them would report an
    architecture no node can run.
    """
    return manifest_platforms_probed(image, reference)[0]


def upstream_platforms(image: str, reference: str) -> set[str] | None:
    """Args:
        image: image name, with or without registry host.
        reference: tag or digest.

    Returns:
        As :func:`manifest_platforms`, but read from the upstream registry
        alone and never cached: a tag still being pushed answers a partial set
        that must not outlive the push, and a mirror may hold such a set. Each
        platform carries its variant (``linux/arm/v6``) unless that variant is
        the one a missing variant implies (``arm64`` ``v8``, ``arm`` ``v7``,
        ``amd64`` ``v1``), which registries list both with and without.
    """
    return _platforms_at(image, reference, variant=True)


def manifest_platforms_probed(
    image: str, reference: str
) -> tuple[set[str] | None, str]:
    """:func:`manifest_platforms` plus which address answered.

    Returns:
        ``(platforms, source)`` where source is ``cache``, ``mirror``,
        ``upstream`` or ``none``.

    The platform set is a property of the image rather than of the registry
    serving it, so the mirror answers it as well as the upstream does and is
    asked first. That matters more here than for a single probe: a sweep over
    every pinned image is ~160 manifest reads, and Docker Hub's anonymous
    allowance is counted per IP and shared by everything else on that address.
    """
    mirrored = mirror_image(image)
    for candidate in probe_order(image):
        digest = manifest_digest(candidate, reference)
        if digest is not None:
            cached = cache_read("platforms", digest)
            if isinstance(cached, list):
                return set(cached), "cache"
        found = _platforms_at(candidate, digest or reference, variant=False)
        if found is not None:
            if digest is not None:
                cache_write("platforms", sorted(found), digest)
            return found, "mirror" if candidate == mirrored else "upstream"
    return None, "none"
