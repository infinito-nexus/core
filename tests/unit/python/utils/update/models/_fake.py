from __future__ import annotations

import hashlib
import io
import json
import tempfile
import zipfile
from pathlib import Path
from typing import Self
from unittest import mock

from utils.cache.artefacts import Artefact
from utils.cache.reset import _reset_cache_for_tests
from utils.models.schema import model_of

OLD = "1" * 40
NEW = "2" * 40
HUB_REPO = "acme/tiny-GGUF"
HUB_NETWORKS_HEAD = (
    "---\n"
    "cache:\n"
    "  repos:\n"
    "    raw-huggingface:\n"
    "      flavor: raw\n"
    "      upstream: https://huggingface.co/\n"
    "  hosts:\n"
    "    huggingface.co:\n"
    "      repo: raw-huggingface\n"
    "  artefacts:\n"
)


class FakeUpstream:
    """
    Args:
        documents: URL to the body upstream answers; any other URL raises,
            so a test never reaches the network.
    """

    def __init__(self, documents: dict[str, bytes]) -> None:
        self.documents = dict(documents)
        self.asked: list[str] = []

    def get(self, url: str, headers: dict[str, str] | None = None) -> bytes:
        self.asked.append(url)
        if url not in self.documents:
            raise OSError(f"network access in a test: {url}")
        return self.documents[url]


def as_json(data: object) -> bytes:
    return json.dumps(data).encode()


def sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def argos_package(*sizes: int) -> bytes:
    """
    Args:
        sizes: the size of each file the package archive lists.

    Returns:
        A zip archive holding one file per size.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for number, size in enumerate(sizes):
            archive.writestr(f"package/file-{number}", b"x" * size)
    return buffer.getvalue()


def model(key: str, role: str = "svc-ai-fixture", **entry: object):
    """
    Args:
        key: the manifest key.
        role: the declaring role.
        entry: the manifest entry beside the required defaults.

    Returns:
        The entry as a `utils.models.schema.Model`.
    """
    purpose = str(entry.get("purpose", "chat"))
    defaults = {"purpose": purpose, "requires": {}, "rank": {purpose: 1}}
    return model_of(key, {**defaults, **entry}, role)


def artefact(
    name: str, url: str, revision: str, sha256: str = "a" * 64, size: str = "10"
) -> Artefact:
    return Artefact(name, url, revision, sha256, size, "svc-ai-fixture")


def hub_url(revision: str, path: str) -> str:
    return f"https://huggingface.co/{HUB_REPO}/resolve/{revision}/{path}"


class FakeRoles:
    """A throwaway ``roles/`` that `utils.cache.hosts` reads instead of the real one."""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.roles = Path(self._tmp.name) / "roles"
        self._patch = mock.patch("utils.cache.hosts.ROLES_DIR", self.roles)

    def write(self, role: str, relative: str, text: str) -> None:
        path = self.roles / role / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        _reset_cache_for_tests()

    def text(self, role: str, relative: str) -> str:
        path = self.roles / role / relative
        return path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir

    def __enter__(self) -> Self:
        self._patch.start()
        _reset_cache_for_tests()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._patch.stop()
        _reset_cache_for_tests()
        self._tmp.cleanup()
