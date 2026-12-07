from __future__ import annotations

import functools
import re
from typing import TYPE_CHECKING, NamedTuple

from utils.cache.yaml import load_yaml_any
from utils.docker.image.custom import custom_image_name
from utils.docker.image.discovery import image_source, is_mirrorable_image
from utils.docker.image.pin import pull_reference
from utils.roles.custom import resolve_role_version
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


class Pins(NamedTuple):
    """
    Args:
        sources: the pull reference of every image a role of the checkout
            pins, e.g.
            ``docker.io/library/postgres:16``.
        bases: the pull reference of the ``FROM`` base of every local build,
            keyed by the ``<name>_custom:<version>`` reference it is tagged
            with; empty for a build whose service declares no image.
    """

    sources: frozenset[str]
    bases: Mapping[str, str]

    def current(self, image: str) -> bool:
        """
        Returns:
            Whether a role still pins or builds *image*.
        """
        return image in self.sources or image in self.bases


@functools.cache
def pins(roles: Path) -> Pins:
    """
    Args:
        roles: the ``roles/`` directory of the checkout.

    Returns:
        The pinned images and local build bases of every role below *roles*.
    """
    sources: set[str] = set()
    bases: dict[str, str] = {}
    for path in sorted(roles.glob(f"*/{ROLE_FILE_META_SERVICES}")):
        services = load_yaml_any(str(path), default_if_missing={})
        if not isinstance(services, dict):
            continue
        role = path.parent.parent.name
        for service in services.values():
            if not isinstance(service, dict):
                continue
            image = str(service.get("image") or "").strip()
            version = resolve_role_version(
                str(service.get("version") or "").strip(), roles
            )
            if not version:
                continue
            source = image_source(image, version) if image else ""
            if source:
                sources.add(source)
            if service.get("custom"):
                name = custom_image_name(
                    service["custom"], functools.partial(entity_name, role)
                )
                bases.setdefault(pull_reference(name, version), source)
    return Pins(frozenset(sources), bases)


HOST = "host "


def host_image(distro: str) -> str:
    """
    Args:
        distro: the distro of the deploy node.

    Returns:
        The stable image field of the node's host scan.
    """
    return f"{HOST}{distro}"


def unprefixed(name: str) -> str:
    """
    Returns:
        *name* without every leading private registry host, e.g. a swarm
        node's ``<node>:5000/``.
    """
    while "/" in name and not is_mirrorable_image(name):
        name = name.split("/", 1)[1]
    return name


def upstream(label: str, prefix: str, pinned: Pins) -> str:
    """
    Args:
        label: the image name the container runs,
            ``[registry/]repository[:tag][@digest]``.
        prefix: the GHCR mirror prefix, see ``INFINITO_GHCR_MIRROR_PREFIX``.
        pinned: the images the roles pin.

    Returns:
        The image reference an issue title names for the running image:
        without digest and without the private registry a
        node or cache serves it from; a mirror copy, or a short name a role
        pins, as the upstream pull reference the mirror scan titles its
        issue with; any other image, such as a local build, as it runs.
    """
    name = unprefixed(label.split("@", 1)[0])
    mirrored = re.fullmatch(
        rf"ghcr\.io/[^/]+/[^/]+/{re.escape(prefix)}/(?P<upstream>.+)", name
    )
    if mirrored is not None:
        name = mirrored["upstream"]
    repository, separator, tag = name.rpartition(":")
    if not separator or "/" in tag:
        return name
    source = image_source(repository, tag)
    return source if mirrored is not None or source in pinned.sources else name
