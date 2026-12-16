"""Round-trip YAML access for the inventory files the inventory CLIs rewrite.

The counterpart to :mod:`.provision.yaml_io`, which reads values. Everything here keeps
comments, quoting and vault tags intact, because host_vars is hand-edited as
often as it is generated.
"""

from __future__ import annotations

import os
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from utils.handler.vault import VaultHandler


def round_trip_yaml() -> YAML:
    """Return a YAML handler configured the way every writer here needs it."""
    handler = YAML(typ="rt")
    handler.preserve_quotes = True
    handler.width = sys.maxsize
    return handler


def as_commented_map(data: Any) -> CommentedMap:
    """Return ``data`` as a CommentedMap, empty when it holds no mapping.

    Args:
        data: whatever a round-trip load returned.
    """
    if isinstance(data, CommentedMap):
        return data
    if data is None:
        return CommentedMap()
    migrated = CommentedMap()
    for key, value in dict(data).items():
        migrated[key] = value
    return migrated


def load_document(path: Path) -> CommentedMap:
    """Return the round-trip document at ``path``, empty when it does not exist.

    Args:
        path: the YAML file to read.
    """
    if not path.exists():
        return CommentedMap()
    with path.open("r", encoding="utf-8") as handle:
        return as_commented_map(round_trip_yaml().load(handle))


def _new_file_mode() -> int:
    umask = os.umask(0)
    os.umask(umask)
    return 0o666 & ~umask


def _restore_metadata(
    descriptor: int, existing: os.stat_result | None, target: Path
) -> None:
    if existing is None:
        os.fchmod(descriptor, _new_file_mode())
        return
    euid = os.geteuid()
    if euid == 0:
        os.fchown(descriptor, existing.st_uid, existing.st_gid)
    elif existing.st_uid != euid:
        raise PermissionError(f"cannot keep owner {existing.st_uid} of {target}")
    elif os.fstat(descriptor).st_gid != existing.st_gid:
        try:
            os.fchown(descriptor, -1, existing.st_gid)
        except PermissionError as exc:
            raise PermissionError(
                f"cannot keep group {existing.st_gid} of {target}: {exc}"
            ) from exc
    os.fchmod(descriptor, stat.S_IMODE(existing.st_mode))


def dump_document(path: Path, document: CommentedMap) -> None:
    """Write ``document`` to ``path``, creating the parent directory.

    Args:
        path: the YAML file to write.
        document: the round-trip document to serialise.
    """
    target = path.resolve() if path.is_symlink() else path
    target.parent.mkdir(parents=True, exist_ok=True)
    existing = target.stat() if target.exists() else None
    descriptor, name = tempfile.mkstemp(
        dir=target.parent, prefix=f".{target.name}.", suffix=".tmp"
    )
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            round_trip_yaml().dump(document, handle)
            handle.flush()
            _restore_metadata(handle.fileno(), existing, target)
            os.fsync(handle.fileno())
        temporary.replace(target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    sync_directory(target.parent)


def sync_directory(directory: Path) -> None:
    """
    Args:
        directory: the directory whose created or renamed names must survive a crash.
    """
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def ensure_map(node: CommentedMap, key: str) -> CommentedMap:
    """Return ``node[key]`` as a CommentedMap, creating it when absent.

    Args:
        node: the parent mapping.
        key: the child key to resolve.
    """
    if key not in node or not isinstance(node.get(key), CommentedMap):
        node[key] = CommentedMap()
    return node[key]


def vault_value(vault_password_file: Path | str, plain: str, name: str) -> Any:
    """Return ``plain`` as a parsed ``!vault`` node ready to assign.

    Args:
        vault_password_file: vault password used to encrypt.
        plain: the secret to encrypt.
        name: the key ansible-vault names the snippet after.

    ansible-vault emits a YAML snippet rather than a value, so the encrypted
    node has to be read back out of it before it can be assigned anywhere.
    """
    snippet = VaultHandler(str(vault_password_file)).encrypt_string(plain, name)
    encrypted = as_commented_map(round_trip_yaml().load(snippet)).get(name)
    if encrypted is None:
        raise SystemExit(f"Failed to parse {name!r} from ansible-vault output.")
    return encrypted
