from __future__ import annotations

import base64
import hashlib
import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import (
    MANAGED_LABEL,
    MANAGER,
    OBJECT_LIMIT,
    ROLE_LABEL,
    WrittenFile,
    content_name,
    dns_label,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

FOLDER_LIMIT = 8 * OBJECT_LIMIT
_READ = 0o444
_RUN = 0o555
_ROOT_ONLY = 0o700


@dataclass(frozen=True)
class Mounted:
    """How one bind mount reaches the pod.

    Attributes:
        secrets: the content per key of each Secret, by its name.
        sources: the file or folder an error names, by the name of the Secret.
        volume: the volume of the pod.
        mount: the mount of the container.
    """

    secrets: dict[str, dict[str, bytes]]
    sources: dict[str, str]
    volume: dict[str, Any]
    mount: dict[str, Any]


def written_files(found: Mapping[str, Mapping[str, Any]]) -> dict[str, WrittenFile]:
    """
    Args:
        found: the entry per file as ``utils.kubernetes.folder.survey`` returns it.

    Returns:
        The files by the same paths.
    """
    return {
        path: WrittenFile(
            base64.b64decode(file["content"]), file["executable"], file["private"]
        )
        for path, file in found.items()
    }


def secret_manifest(
    role: str, name: str, data: Mapping[str, bytes], source: str
) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        name: the name of the Secret.
        data: its content per key.
        source: the file or key named when the content is too large.

    Returns:
        The immutable Secret with the labels of the role.

    Raises:
        RenderError: the content is larger than ``OBJECT_LIMIT``.
    """
    encoded = {
        key: base64.b64encode(value).decode() for key, value in sorted(data.items())
    }
    size = sum(len(key) + len(value) for key, value in encoded.items())
    if size > OBJECT_LIMIT:
        raise RenderError(
            f"{role}: {source} makes a Secret of {size} bytes; "
            f"Kubernetes accepts {OBJECT_LIMIT}"
        )
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {
            "name": name,
            "namespace": role,
            "labels": {ROLE_LABEL: role, MANAGED_LABEL: MANAGER},
        },
        "type": "Opaque",
        "immutable": True,
        "data": encoded,
    }


def _mode(file: WrittenFile) -> int:
    mode = _RUN if file.executable else _READ
    return mode & _ROOT_ONLY if file.private else mode


def _key(path: str) -> str:
    return hashlib.sha256(path.encode()).hexdigest()[:32]


def _encoded(path: str, file: WrittenFile) -> int:
    return len(_key(path)) + (len(file.content) + 2) // 3 * 4


def _parts(files: Mapping[str, WrittenFile]) -> list[list[str]]:
    parts: list[list[str]] = []
    room = 0
    for path in sorted(files):
        size = _encoded(path, files[path])
        if not parts or size > room:
            parts.append([])
            room = OBJECT_LIMIT
        parts[-1].append(path)
        room -= size
    return parts


def mounted(
    role: str, source: str, target: str, files: Mapping[str, WrittenFile]
) -> Mounted:
    """
    Args:
        role: the role id, for an error.
        source: the path on the host.
        target: the path in the container.
        files: the files by their path below ``source``; the path ``""`` stands
            for ``source`` itself being a file.

    Returns:
        The Secrets and the read-only mount. A folder takes as many Secrets as
        its size needs, because one holds no more than ``OBJECT_LIMIT``.

    Raises:
        RenderError: the folder is larger than ``FOLDER_LIMIT``.
    """
    base = re.sub(r"[^a-z0-9]+", "-", PurePosixPath(source).name.lower()).strip("-")
    identity = hashlib.sha256(source.encode()).hexdigest()[:8]
    mount = {"mountPath": target, "readOnly": True}
    if "" in files:
        name = dns_label(f"file-{base[:40]}-{identity}", role)
        data = {"content": files[""].content}
        secret = content_name(name, data)
        return Mounted(
            {secret: data},
            {secret: source},
            {
                "name": name,
                "secret": {"secretName": secret, "defaultMode": _mode(files[""])},
            },
            {"name": name, "subPath": "content", **mount},
        )
    size = sum(_encoded(path, file) for path, file in files.items())
    if size > FOLDER_LIMIT:
        raise RenderError(
            f"{role}: the folder {source} holds {size} bytes; the cluster keeps at "
            f"most {FOLDER_LIMIT} of a folder as Secrets, so it needs a volume"
        )
    name = dns_label(f"dir-{base[:40]}-{identity}", role)
    parts, secrets = {}, {}
    for index, part in enumerate(_parts(files)):
        data = {_key(path): files[path].content for path in part}
        secret = content_name(f"{name}-{index}", data)
        parts[secret], secrets[secret] = part, data
    content = {
        "projected": {
            "sources": [
                {
                    "secret": {
                        "name": secret,
                        "items": [
                            {
                                "key": _key(path),
                                "path": path,
                                "mode": _mode(files[path]),
                            }
                            for path in part
                        ],
                    }
                }
                for secret, part in parts.items()
            ]
        }
    }
    return Mounted(
        secrets,
        {secret: str(PurePosixPath(source, part[0])) for secret, part in parts.items()},
        {"name": name, **(content if files else {"emptyDir": {}})},
        {"name": name, **mount},
    )
