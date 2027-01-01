from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.kubernetes.backup.central import (
    check_owners,
    databases_of,
    operated_by,
)
from utils.kubernetes.backup.content import restore_database, restore_files
from utils.kubernetes.backup.copies import Copy, copy_of, read, with_rest
from utils.kubernetes.backup.errors import BackupError, LostError
from utils.kubernetes.backup.folders import named, way_to
from utils.kubernetes.backup.generation import (
    LOST,
    open_generation,
    repository_of,
)
from utils.kubernetes.backup.helper import Volume
from utils.kubernetes.backup.settings import Central
from utils.kubernetes.backup.workloads import (
    RESTORE_MARK,
    await_ready,
    claims_of,
    mounting,
    name_of,
    start,
    stop,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from utils.kubernetes.backup.cluster import Cluster
    from utils.kubernetes.backup.settings import App, Settings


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

    def saved(self) -> dict[str, dict[str, Any]]:
        """
        Returns:
            What the manifest says about the saved claims of each role. A
            central database that was saved without an app belongs to the app that
            has it by now.
        """
        saved: dict[str, dict[str, Any]] = {}
        for what, entry in sorted(self.document["volumes"].items()):
            role, _, claim = what.partition("/")
            saved.setdefault(role, {})[claim] = entry
        for app in self.settings.apps:
            for database in app.central:
                entry = saved.get(database.role, {}).pop(database.claim, None)
                if entry:
                    saved.setdefault(app.role, {}).setdefault(database.claim, entry)
        return {role: entries for role, entries in saved.items() if entries}

    def chosen(self, wanted: list[str]) -> list[tuple[App, dict[str, Any]]]:
        """
        Args:
            wanted: roles to restore, every saved one without any.

        Returns:
            Each role with what ``saved`` says about it.

        Raises:
            BackupError: the generation holds nothing of a role, a role does not
                run in this cluster, or the manifest has an impossible name.
        """
        saved = self.saved()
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
        return [(with_rest(apps[role], saved[role]), saved[role]) for role in roles]

    def is_back(self, what: str) -> bool:
        """
        Args:
            what: a volume or a central database that the cluster had lost before
                the backup.

        Returns:
            Whether the cluster has it again, or the app needs it.
        """
        role, _, claim = what.partition("/")
        needed = {
            database.claim
            for app in self.settings.apps
            if app.role == role
            for database in app.central
        }
        try:
            is_deployed = self.cluster.has_namespace(role)
        except LostError:
            return False
        if not is_deployed:
            return False
        held = map(name_of, self.cluster.listed(role, "persistentvolumeclaims"))
        workloads = self.cluster.listed(role, "deployments")
        return claim in {*held, *needed} or any(mounting(workloads, claim))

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
        if not is_incomplete_enough:
            self.refuse(lacking)
        return apps

    def refuse(self, lacking: list[str]) -> None:
        """
        Args:
            lacking: what the generation does not hold.

        Raises:
            BackupError: there is something.
        """
        if lacking:
            raise BackupError(
                f"{self.generation} does not hold {', '.join(lacking)}; take "
                "another backup for it, or bring back the rest with --incomplete"
            )

    def there(self, app: App, saved: Mapping[str, Any]) -> set[str]:
        """
        Args:
            app: the role to restore.
            saved: what the manifest says about its saved claims.

        Returns:
            What the cluster has of the role: its claims, and its databases in a
            central engine by the names a backup gives them. The claims below an
            engine are not among them.

        Raises:
            BackupError: the generation holds files of an instance of an engine,
                or an engine does not tell its databases.
        """
        listed = self.cluster.listed(app.role, "persistentvolumeclaims")
        operated = {name_of(claim) for claim in listed if operated_by(claim)}
        files = sorted(operated & saved.keys())
        if files:
            raise BackupError(
                f"{', '.join(files)} of {app.role} are instances of an engine, and "
                "files never replace them; each app brings its own database back"
            )
        found = {*map(name_of, listed)} - operated
        for role, engine in sorted({(item.role, item.cluster) for item in app.central}):
            if not self.cluster.has_namespace(role):
                continue
            seconds = self.settings.start_seconds
            names = databases_of(self.cluster, role, engine, seconds)
            found |= {
                item.claim
                for item in app.central
                if (item.role, item.cluster) == (role, engine) and item.name in names
            }
        return found

    def needed(
        self, app: App, saved: Mapping[str, Any], workloads: list[dict[str, Any]]
    ) -> set[str]:
        """
        Args:
            app: the role to restore.
            saved: what the manifest says about its saved claims.
            workloads: its Deployments.

        Returns:
            The claims its services mount, and those of its databases that the
            backup knows. A database that no app has is not among them.
        """
        unsaved = {
            what.removeprefix(f"{app.role}/")
            for what in (*self.document["failed"], *self.document["left_out"])
            if what.startswith(f"{app.role}/")
        }
        specs = [item["spec"]["template"]["spec"] for item in workloads]
        rest = {item.claim for item in app.central if item.role == app.role}
        databases = (app.dumps().keys() - rest) & {*saved, *unsaved}
        return databases.union(*map(claims_of, specs))

    def tell(self, role: str, absent: list[str], newer: list[str]) -> None:
        """
        Args:
            role: the role to restore.
            absent: the claims only the backup holds.
            newer: the claims only the cluster holds.
        """
        for claim in absent:
            self.say(f"not in the cluster, so it stays in the backup: {role}/{claim}")
        for claim in newer:
            what = f"{role}/{claim}"
            is_lost = self.document["left_out"].get(what) == LOST
            if what not in self.document["failed"] and not is_lost:
                self.say(f"not in this backup, so it stays as it is: {what}")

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
            BackupError: the cluster has no place for a volume, or the app has a
                database in a central engine that the generation does not hold.
        """
        role = app.role
        held = self.there(app, saved)
        if not is_incomplete_enough:
            central = {database.claim for database in app.central}
            newer = sorted((central & held) - saved.keys())
            self.refuse([f"{role}/{claim}" for claim in newer])
        absent = sorted(saved.keys() - held)
        missed = sorted(self.needed(app, saved, workloads) - held)
        if missed:
            raise BackupError(f"{role} has no volume {', '.join(missed)}; deploy it")
        if absent == sorted(saved):
            raise BackupError(f"{role} has none of the saved volumes any more")
        if absent and not is_incomplete_enough:
            raise BackupError(
                f"{role} has no volume {', '.join(absent)}, and none of its services "
                "mounts it; bring back the rest with --incomplete"
            )
        self.tell(role, absent, sorted(held - saved.keys()))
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
            BackupError: the cluster has no place for a volume, an administrator
                owns a central database, or the generation lost a part of what it
                saved.
        """
        role = app.role
        if not self.cluster.has_namespace(role):
            raise BackupError(f"{role} is not deployed")
        workloads = self.cluster.listed(role, "deployments")
        placed = self.placed(
            app, saved, workloads, is_incomplete_enough=is_incomplete_enough
        )
        central = [database for database in app.central if database.claim in placed]
        check_owners(self.cluster, central)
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
                if isinstance(database, Central):
                    databases_of(cluster, database.role, database.cluster, seconds)
                else:
                    await_ready(cluster, role, database.service, seconds)
                given = (copy.source, copy.digest, role, database, copy.extensions)
                restore_database(cluster, *given)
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
