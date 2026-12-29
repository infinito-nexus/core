from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from utils.kubernetes.backup.content import (
    check_dump,
    check_files,
    dump_path,
    restore_database,
    restore_files,
)
from utils.kubernetes.backup.errors import BackupError, LostError
from utils.kubernetes.backup.folders import named, way_to
from utils.kubernetes.backup.generation import (
    LOST,
    open_generation,
    repository_of,
)
from utils.kubernetes.backup.helper import Volume
from utils.kubernetes.backup.workloads import (
    RESTORE_MARK,
    await_ready,
    claims_of,
    mounting,
    name_of,
    start,
    stop,
)
from utils.recovery import manifest
from utils.recovery.layout import FILES_DIR

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from utils.kubernetes.backup.cluster import Cluster
    from utils.kubernetes.backup.settings import App, Settings


@dataclass(frozen=True)
class Copy:
    """
    Attributes:
        claim: the claim it belongs to.
        source: the saved folder or dump.
        digest: the checksum of the SQL in a dump, empty for a folder.
    """

    claim: str
    source: Path
    digest: str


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
        What is brought back, complete as it was saved.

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
    if not source.exists():
        raise BackupError(f"{source} is missing")
    if database:
        return Copy(claim, source, check_dump(source, database.engine, saved))
    check_files(source, saved)
    return Copy(claim, source, "")


class Restore:
    """
    Args:
        cluster: the cluster.
        settings: what the deploy gave.
        generation: the folder of a generation. It stays open until the program
            ends, and the clean-up of old backups deletes no folder that a
            program holds open.
        say: takes a line for the administrator.

    Raises:
        BackupError: the generation is not finished, or another account could
            have filled or replaced it.
    """

    def __init__(
        self,
        cluster: Cluster,
        settings: Settings,
        generation: Path,
        say: Callable[[str], Any],
    ) -> None:
        self.cluster = cluster
        self.settings = settings
        self.generation = generation
        self.say = say
        self.folder = way_to(open_generation(settings, generation))
        self.document = read(generation, self.folder)

    def chosen(self, wanted: list[str]) -> list[tuple[App, dict[str, Any]]]:
        """
        Args:
            wanted: roles to restore, every saved one without any.

        Returns:
            Each role with what the manifest says about its saved claims.

        Raises:
            BackupError: the generation holds nothing of a role, or a role does
                not run in this cluster.
        """
        saved: dict[str, dict[str, Any]] = {}
        for what, entry in sorted(self.document["volumes"].items()):
            role, _, claim = what.partition("/")
            saved.setdefault(role, {})[claim] = entry
        absent = sorted(set(wanted) - saved.keys())
        if absent:
            raise BackupError(f"{self.generation} holds nothing of {', '.join(absent)}")
        apps = {app.role: app for app in self.settings.apps}
        roles = sorted({*(wanted or saved)})
        strange = [role for role in roles if role not in apps]
        if strange:
            raise BackupError(
                f"the inventory has no {', '.join(strange)}; deploy it, or name the "
                "roles to restore"
            )
        return [(apps[role], saved[role]) for role in roles]

    def is_back(self, what: str) -> bool:
        """
        Args:
            what: a volume that the cluster had lost before the backup.

        Returns:
            Whether the cluster has it again, or a Deployment waits for it.
        """
        role, _, claim = what.partition("/")
        try:
            is_deployed = self.cluster.has_namespace(role)
        except LostError:
            return False
        if not is_deployed:
            return False
        held = map(name_of, self.cluster.listed(role, "persistentvolumeclaims"))
        workloads = self.cluster.listed(role, "deployments")
        return claim in held or any(mounting(workloads, claim))

    def lacking(self, wanted: list[str]) -> list[str]:
        """
        Args:
            wanted: roles to restore, every one without any.

        Returns:
            What their apps need and the generation does not hold: it failed to
            save it, or the cluster had lost it before.
        """
        left_out = self.document["left_out"].items()
        lost = [what for what, why in left_out if why == LOST]
        return sorted(
            what
            for what in (*self.document["failed"], *lost)
            if (not wanted or what.partition("/")[0] in wanted)
            and (what not in lost or self.is_back(what))
        )

    def plan(
        self, wanted: list[str], *, is_incomplete_enough: bool
    ) -> list[tuple[App, dict[str, Any]]]:
        """
        Args:
            wanted: roles to restore, every saved one without any.
            is_incomplete_enough: whether an app comes back although the
                generation lacks a part of it.

        Returns:
            What ``chosen`` finds.

        Raises:
            BackupError: the generation is not enough for what is wanted.
        """
        apps, lacking = self.chosen(wanted), self.lacking(wanted)
        if lacking and not is_incomplete_enough:
            raise BackupError(
                f"{self.generation} does not hold {', '.join(lacking)}; take "
                "another backup for it, or bring back the rest with --incomplete"
            )
        return apps

    def placed(
        self,
        app: App,
        saved: Mapping[str, Any],
        workloads: list[dict[str, Any]],
        *,
        is_incomplete_enough: bool,
    ) -> dict[str, Any]:
        """
        Args:
            app: the role to restore.
            saved: what the manifest says about its saved claims.
            workloads: its Deployments.
            is_incomplete_enough: whether a claim that no service needs any more
                may stay in the backup.

        Returns:
            What the manifest says about the claims the cluster has a place for.
            What only one side holds is named.

        Raises:
            BackupError: the cluster has no place for a volume.
        """
        role = app.role
        held = {*map(name_of, self.cluster.listed(role, "persistentvolumeclaims"))}
        absent = sorted(saved.keys() - held)
        unsaved = {
            what.removeprefix(f"{role}/")
            for what in (*self.document["failed"], *self.document["left_out"])
            if what.startswith(f"{role}/")
        }
        databases = app.dumps().keys() & {*saved, *unsaved}
        specs = [item["spec"]["template"]["spec"] for item in workloads]
        missed = sorted(databases.union(*map(claims_of, specs)) - held)
        if missed:
            raise BackupError(f"{role} has no volume {', '.join(missed)}; deploy it")
        if absent == sorted(saved):
            raise BackupError(f"{role} has none of the saved volumes any more")
        if absent and not is_incomplete_enough:
            raise BackupError(
                f"{role} has no volume {', '.join(absent)}, and none of its services "
                "mounts it; bring back the rest with --incomplete"
            )
        for claim in absent:
            self.say(f"not in the cluster, so it stays in the backup: {role}/{claim}")
        for claim in sorted(held - saved.keys()):
            what = f"{role}/{claim}"
            is_lost = self.document["left_out"].get(what) == LOST
            if what not in self.document["failed"] and not is_lost:
                self.say(f"not in this backup, so it stays as it is: {what}")
        return {claim: entry for claim, entry in saved.items() if claim in held}

    def check(
        self, app: App, saved: Mapping[str, Any], *, is_incomplete_enough: bool
    ) -> tuple[list[dict[str, Any]], list[Copy]]:
        """
        Args:
            app: the role to restore.
            saved: what the manifest says about its saved claims.
            is_incomplete_enough: whether a claim that no service needs any more
                may stay in the backup.

        Returns:
            The Deployments that stand still during the restore, and what is
            brought back.

        Raises:
            BackupError: the cluster has no place for a volume, or the generation
                lost a part of what it saved.
        """
        role = app.role
        if not self.cluster.has_namespace(role):
            raise BackupError(f"{role} is not deployed")
        workloads = self.cluster.listed(role, "deployments")
        placed = self.placed(
            app, saved, workloads, is_incomplete_enough=is_incomplete_enough
        )
        copies = [
            copy_of(self.folder, app, claim, entry) for claim, entry in placed.items()
        ]
        databases = {database.service for database in app.databases}
        return [item for item in workloads if name_of(item) not in databases], copies

    def app(
        self, app: App, saved: Mapping[str, Any], *, is_incomplete_enough: bool
    ) -> None:
        """
        Args:
            app: the role to restore.
            saved: what the manifest says about its saved claims.
            is_incomplete_enough: whether a claim that no service needs any more
                may stay in the backup.

        Raises:
            BackupError: the app did not get all of its data. From the first
                change on it stays stopped, so that it never runs with half of it.
        """
        cluster, role, seconds = self.cluster, app.role, self.settings.start_seconds
        workloads, copies = self.check(
            app, saved, is_incomplete_enough=is_incomplete_enough
        )
        stop(cluster, role, workloads, RESTORE_MARK, seconds)
        for copy in copies:
            database = app.dumps().get(copy.claim)
            if database:
                await_ready(cluster, role, database.service, seconds)
                restore_database(cluster, copy.source, copy.digest, role, database)
            else:
                volume = Volume(role, copy.claim, workloads)
                restore_files(cluster, copy.source, volume, self.settings)
            self.say(f"restored {role}/{copy.claim}")
        start(cluster, role, RESTORE_MARK, seconds)

    def run(self, wanted: list[str], *, is_incomplete_enough: bool) -> None:
        """
        Args:
            wanted: roles to restore, every saved one without any.
            is_incomplete_enough: whether an app comes back although the
                generation lacks a part of it, or holds a claim that no service
                needs any more.

        Raises:
            BackupError: a role is not restored. The others are, unless nothing
                was changed at all.
        """
        problems = []
        with repository_of(self.settings).locked():
            apps = self.plan(wanted, is_incomplete_enough=is_incomplete_enough)
            for what in self.lacking(wanted):
                self.say(f"not in this backup, so it stays as it is: {what}")
            for app, saved in apps:
                try:
                    self.app(app, saved, is_incomplete_enough=is_incomplete_enough)
                except BackupError as exc:
                    problems.append(app.role)
                    self.say(f"FAILED {app.role}: {named(str(exc))}")
        if problems:
            raise BackupError(f"not restored: {', '.join(problems)}; see above")
