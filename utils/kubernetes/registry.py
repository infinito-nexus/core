"""The sign-in with which the pods of one role read the images it built."""

from __future__ import annotations

import json
from fnmatch import fnmatchcase

from utils.kubernetes.errors import RenderError

HUB = {"index.docker.io": "docker.io"}
API_PATHS = {"v1", "v2"}


def opens(entry: str, image: str) -> bool:
    """
    Args:
        entry: a key below ``auths`` of a ``config.json`` of Docker: a host, with
            or without a scheme, a wildcard and a path.
        image: the full name of an image.

    Returns:
        Whether the sign-in of the entry counts for the image.
    """
    host, _, path = entry.rsplit("://", maxsplit=1)[-1].partition("/")
    image_host, _, image_path = image.partition("/")
    path = path.strip("/")
    return fnmatchcase(image_host, HUB.get(host, host)) and (
        path in {"", *API_PATHS} or f"{image_path}/".startswith(f"{path}/")
    )


def logins_for(role: str, images: list[str], config: bytes) -> bytes:
    """
    Args:
        role: the role id.
        images: the full names of the images the role built.
        config: a ``config.json`` of Docker with every sign-in of the cluster.

    Returns:
        A ``config.json`` with only the sign-ins that open one of the images,
        empty where the registry asks for no password.

    Raises:
        RenderError: the file holds sign-ins, and none opens an image.
    """
    held = json.loads(config).get("auths") or {}
    kept = {
        entry: login
        for entry, login in held.items()
        if any(opens(entry, image) for image in images)
    }
    if held and images and not kept:
        raise RenderError(
            f"{role}: secrets.credentials.registry_pull of svc-k8s-api holds no "
            f"sign-in for {images[0].partition('/')[0]}; name the registry of "
            "KUBERNETES_REGISTRY there, or leave it empty when the registry asks "
            "for no password"
        )
    return json.dumps({"auths": kept}).encode() if kept else b""
