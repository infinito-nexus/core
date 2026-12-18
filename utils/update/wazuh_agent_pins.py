"""Pin the Arch Linux agent source of every manager version the updater moves to.

On Arch Linux, ``sys-svc-wazuh-agent`` builds the agent of the manager's
version from Wazuh's release tarball, and only from source whose SHA-256 and
``make deps`` manifest match ``WAZUH_AGENT_SOURCE_PINS`` in its
``vars/main.yml``. A bump of ``web-app-wazuh``'s ``services.manager.version``
without those pins fails every Arch deploy, so the Docker image updater
computes them before it writes the new version, the same way the role's README
describes: the tarball's SHA-256, then ``make -C src/src TARGET=agent deps``
and ``files/shell/deps_manifest.sh`` in two fresh unpacks, which must agree.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING

from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

if TYPE_CHECKING:
    from collections.abc import Callable

MANAGER_ROLE = "web-app-wazuh"
MANAGER_SERVICE = "manager"
AGENT_ROLE = "sys-svc-wazuh-agent"
PINS_KEY = "WAZUH_AGENT_SOURCE_PINS"
SOURCE_URL = "https://github.com/wazuh/wazuh/archive/v{version}.tar.gz"
DEPS_MANIFEST = Path("files") / "shell" / "deps_manifest.sh"
TIMEOUT_SECONDS = 300
USER_AGENT = "infinito-nexus-version-source"
PIN_INDENT = "  "


def fetch_tarball(version: str, dest: Path) -> None:
    """Download the release tarball of *version* to *dest*.

    Args:
        version: the Wazuh version, e.g. ``4.14.11``.
        dest: the file to write.
    """
    request = urllib.request.Request(  # noqa: S310 - fixed https:// GitHub release URL
        SOURCE_URL.format(version=version), headers={"User-Agent": USER_AGENT}
    )
    with (
        urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response,  # noqa: S310 - same fixed URL
        dest.open("wb") as handle,
    ):
        shutil.copyfileobj(response, handle)


def _refuse_unsafe(members: list[tarfile.TarInfo], root: Path) -> None:
    """Refuse members that would land outside the unpack directory.

    Args:
        members: the archive members, already stripped of the top directory.
        root: the unpack directory.

    Raises:
        RuntimeError: a member resolves outside *root*, or is a link.
    """
    base = root.resolve()
    for member in members:
        inside = (base / member.name).resolve().is_relative_to(base)
        if not inside or member.issym() or member.islnk():
            raise RuntimeError(f"unsafe member in the release tarball: {member.name}")


def deps_manifest(tarball: Path, manifest_script: Path) -> dict[str, str]:
    """Unpack *tarball* in a fresh directory, run ``make deps`` and hash every dependency.

    Args:
        tarball: the release tarball.
        manifest_script: the role's ``deps_manifest.sh``.

    Returns:
        Each top-level entry of ``src/src/external`` mapped to the SHA-256 of its
        file manifest.

    Raises:
        subprocess.CalledProcessError: ``make deps`` or the manifest script failed.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "src"
        root.mkdir()
        with tarfile.open(tarball) as archive:
            members = archive.getmembers()
            prefix = members[0].name.split("/", 1)[0] + "/"
            for member in members:
                member.name = member.name.removeprefix(prefix)
            kept = [m for m in members if m.name]
            _refuse_unsafe(kept, root)
            if hasattr(tarfile, "data_filter"):
                archive.extractall(root, members=kept, filter="data")
            else:
                archive.extractall(root, members=kept)  # noqa: S202 - members checked by _refuse_unsafe
        subprocess.run(
            ["make", "-C", str(root / "src"), "TARGET=agent", "deps"],
            check=True,
            capture_output=True,
        )
        out = subprocess.run(
            ["bash", str(manifest_script)],
            cwd=root / "src",
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    return dict(line.split(" ", 1) for line in out.splitlines() if line)


def source_pins(
    version: str,
    manifest_script: Path,
    fetch: Callable[[str, Path], None] = fetch_tarball,
    manifest: Callable[[Path, Path], dict[str, str]] = deps_manifest,
) -> dict[str, object]:
    """Return the ``WAZUH_AGENT_SOURCE_PINS`` entry of *version*.

    Args:
        version: the manager version the updater moves to.
        manifest_script: the role's ``deps_manifest.sh``.
        fetch: downloads the tarball of a version to a path.
        manifest: hashes the dependencies of a tarball in one fresh unpack.

    Returns:
        ``{source, deps}`` as the role compares them.

    Raises:
        RuntimeError: two fresh ``make deps`` runs disagree, so the
            dependencies are not reproducible and must not be pinned.
    """
    with tempfile.TemporaryDirectory() as tmp:
        tarball = Path(tmp) / "source.tar.gz"
        fetch(version, tarball)
        with tarball.open("rb") as handle:
            source = hashlib.file_digest(handle, "sha256").hexdigest()
        first = manifest(tarball, manifest_script)
        second = manifest(tarball, manifest_script)
    if first != second or not first:
        changed = sorted(
            k for k in first.keys() | second.keys() if first.get(k) != second.get(k)
        )
        raise RuntimeError(
            f"Wazuh {version}: two fresh make deps runs disagree on {changed or 'every entry'}; "
            "not pinning unreproducible dependencies"
        )
    return {"source": source, "deps": dict(sorted(first.items()))}


def pinned_versions(vars_text: str) -> set[str]:
    """Return the versions *vars_text* already pins.

    Args:
        vars_text: the agent role's ``vars/main.yml``.
    """
    return set((load_yaml_str(vars_text) or {}).get(PINS_KEY) or {})


def with_pins(vars_text: str, version: str, pins: dict[str, object]) -> str:
    """Return *vars_text* with *version*'s pins appended to ``WAZUH_AGENT_SOURCE_PINS``.

    Args:
        vars_text: the agent role's ``vars/main.yml``.
        version: the version to pin.
        pins: its ``{source, deps}``.

    Raises:
        ValueError: the file has no ``WAZUH_AGENT_SOURCE_PINS`` block.
    """
    lines = vars_text.splitlines(keepends=True)
    try:
        start = next(
            i for i, line in enumerate(lines) if line.startswith(f"{PINS_KEY}:")
        )
    except StopIteration as error:
        raise ValueError(f"no {PINS_KEY} block") from error
    end = start + 1
    while end < len(lines) and (
        lines[end].startswith(PIN_INDENT) or not lines[end].strip()
    ):
        end += 1
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    block = [
        f'{PIN_INDENT}"{version}":\n',
        f'{PIN_INDENT * 2}source: "{pins["source"]}"\n',
        f"{PIN_INDENT * 2}deps:\n",
    ]
    block += [
        f'{PIN_INDENT * 3}"{name}": "{digest}"\n'
        for name, digest in pins["deps"].items()
    ]
    return "".join(lines[:end] + block + lines[end:])


def pin_manager_bump(config_path: Path, version: str) -> Path | None:
    """Pin *version*'s agent source before the manager moves to it.

    Args:
        config_path: ``roles/web-app-wazuh/meta/services.yml``.
        version: the manager version the updater writes.

    Returns:
        The agent role's ``vars/main.yml`` when it gained pins, ``None`` when
        *version* was already pinned.

    Raises:
        RuntimeError: the pins cannot be computed reproducibly; the caller
            writes no version then.
    """
    roles_dir = next(parent for parent in config_path.parents if parent.name == "roles")
    agent_dir = roles_dir / AGENT_ROLE
    vars_path = agent_dir / ROLE_FILE_VARS_MAIN
    text = vars_path.read_text(  # nocheck: cache-read — read-then-write of the same file; cached read would go stale
        encoding="utf-8"
    )
    if version in pinned_versions(text):
        return None
    pins = source_pins(version, agent_dir / DEPS_MANIFEST)
    vars_path.write_text(with_pins(text, version, pins), encoding="utf-8")
    return vars_path
