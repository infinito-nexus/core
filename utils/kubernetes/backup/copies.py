from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from utils.kubernetes.backup.central import check_name, engine_of
from utils.kubernetes.backup.content import check_dump, check_files, dump_path
from utils.kubernetes.backup.errors import BackupError
from utils.kubernetes.backup.settings import Central
from utils.recovery import manifest
from utils.recovery.layout import FILES_DIR

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from utils.kubernetes.backup.settings import App


@dataclass(frozen=True)
class Copy:
    """
    Attributes:
        claim: the claim it belongs to.
        source: the saved folder or dump.
        digest: the checksum of the SQL in a dump, empty for a folder.
        extensions: what a central database needs beside its dump.
    """

    claim: str
    source: Path
    digest: str
    extensions: tuple[str, ...] = ()


def read(generation: Path, folder: Path) -> dict[str, Any]:
    """
    Args:
        generation: where a generation lies, for a message.
        folder: the way to it.

    Returns:
        Its manifest.

    Raises:
        BackupError: the generation is not finished.
    """
    try:
        document = manifest.read(folder)
    except ValueError as exc:
        raise BackupError(f"{generation}: {exc}") from exc
    if not document or not document.get("volumes"):
        raise BackupError(f"{generation} is no finished backup of a cluster")
    return document


def copy_of(folder: Path, app: App, claim: str, saved: Mapping[str, Any]) -> Copy:
    """
    Args:
        folder: the folder of a generation.
        app: the role to restore.
        claim: one of its saved claims.
        saved: what the manifest says about the claim.

    Returns:
        What is brought back, complete as it was saved. The dump of a central
        database lies with its engine when no app had it at that time.

    Raises:
        BackupError: the generation lost a part of it, or holds another kind of
            copy than the app needs.
    """
    database = app.dumps().get(claim)
    source = (
        dump_path(folder, app.role, database)
        if database
        else folder / app.role / claim / FILES_DIR
    )
    if isinstance(database, Central) and not source.exists():
        source = dump_path(folder, database.role, database)
    if not source.exists():
        raise BackupError(f"{source} is missing")
    if database:
        digest = check_dump(source, database.engine, saved)
        extensions = tuple(map(check_name, saved.get("extensions", ())))
        return Copy(claim, source, digest, extensions)
    check_files(source, saved)
    return Copy(claim, source, "")


def with_rest(app: App, saved: Mapping[str, Any]) -> App:
    """
    Args:
        app: the role to restore.
        saved: what the manifest says about its saved claims.

    Returns:
        The role, and for a central engine also the databases that were saved
        with it because no app had them.

    Raises:
        BackupError: the manifest has a name for one that no database can have,
            or an engine that no backup knows.
    """
    found = []
    for claim, entry in saved.items():
        role, _, cluster = entry.get("central", "").partition("/")
        if role == app.role and claim not in app.dumps():
            engine = entry["engine"]
            engine_of(engine)
            name = check_name(claim.removeprefix(f"{engine}_"))
            found.append(Central(role, cluster, engine, name))
    return replace(app, central=(*app.central, *found))
