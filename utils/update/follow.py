"""Hold a Docker Hub pin to the release a moving tag points at.

A ``meta/services.yml`` entity that sets ``follow: <tag>`` only moves to a
newer tag of the same shape whose digest equals the one ``<tag>`` points at.
Ubuntu's ``latest`` names the newest LTS release and Fedora's the newest
stable one, while the higher numbers (Ubuntu's interim releases, Fedora's
rawhide) point elsewhere.

``follow: requires-python`` holds a ``python`` base that pip-installs core to
the minors ``requires-python`` of pyproject.toml admits, since pip refuses
core on any other.
"""

from __future__ import annotations

import sys

from utils.docker.registry import manifest_digest
from utils.requires_python import FOLLOW, requires_python, supported_minors
from utils.update.base import version_depth, version_flavor, version_key


def tag_digest(image: str, tag: str) -> str:
    """Return the digest the registry serves for ``image:tag``.

    Args:
        image: Docker Hub reference.
        tag: the tag to resolve.

    Raises:
        RuntimeError: the registry serves no digest for the tag.
    """
    digest = manifest_digest(image, tag)
    if digest is None:
        raise RuntimeError(f"{image}:{tag}: the registry serves no digest")
    return digest


def followed_tags(
    image: str, tags: list[str], config: object, current: str
) -> list[str]:
    """Narrow *tags* to the newer releases the entity's ``follow`` tag names.

    Args:
        image: the entity's Docker Hub image.
        tags: the registry's tags for that image.
        config: one entity of ``meta/services.yml``; without ``follow`` every
            tag is kept.
        current: the pinned version.

    Returns:
        The tags unchanged without ``follow``; with ``follow: requires-python``
        the newer tags of the pin's depth and flavor on a Python 3 minor that
        ``requires-python`` admits; otherwise the newer ones that share the
        followed tag's digest, and none when the registry cannot be read, which
        is reported on stderr.
    """
    follow = config.get("follow") if isinstance(config, dict) else None
    if follow is None:
        return tags
    newer = [
        tag
        for tag in tags
        if version_depth(tag) == version_depth(current)
        and version_flavor(tag) == version_flavor(current)
        and version_key(tag) > version_key(current)
    ]
    if follow == FOLLOW:
        minors = supported_minors(requires_python())
        kept = [
            tag
            for tag in newer
            if version_key(tag)[0] == 3 and version_key(tag)[1] in minors
        ]
        print(
            f"[follow] {image}:{current}: requires-python admits "
            f"{kept or 'none'} among newer {newer or 'none'}",
            file=sys.stderr,
        )
        return kept
    try:
        target = tag_digest(image, str(follow))
        kept = [tag for tag in newer if tag_digest(image, tag) == target]
    except RuntimeError as exc:
        print(
            f"[follow] WARN {image}:{current}: registry digests unreadable "
            f"({type(exc).__name__}: {exc}); proposing nothing",
            file=sys.stderr,
        )
        return []
    print(
        f"[follow] {image}:{current}: {follow} matches {kept or 'none'} "
        f"among newer {newer or 'none'}",
        file=sys.stderr,
    )
    return kept
