from __future__ import annotations

import itertools
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from utils.kubernetes.backup.central import (
    ENGINE,
    databases_of,
    kept_by_nobody,
    odd_names,
    operated_by,
)
from utils.kubernetes.backup.content import save_database, save_files
from utils.kubernetes.backup.errors import (
    BackupError,
    BusyError,
    LateError,
    LostError,
)
from utils.kubernetes.backup.folders import named
from utils.kubernetes.backup.generation import (
    LOST,
    Generation,
    repository_of,
    written,
)
from utils.kubernetes.backup.helper import Volume, sweep
from utils.kubernetes.backup.selection import (
    BY_META,
    BY_SERVICE,
    left_out,
    missing,
    to_stop,
)
from utils.kubernetes.backup.settings import Central, is_database
from utils.kubernetes.backup.workloads import (
    BACKUP_MARK,
    RESTORE_MARK,
    mark_of,
    name_of,
    start,
    stop,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping
    from pathlib import Path

    from utils.kubernetes.backup.cluster import Cluster
    from utils.kubernetes.backup.settings import App, Settings

BY_OPERATOR = "an instance of an engine, whose databases are dumped one by one"
ABSENT = "the cluster has no namespace for it yet"
ABSENT_DATABASE = "the engine has no such database"
STRAY = "it is no longer in the inventory, and still runs in the cluster"


@contextmanager
def standing_still(
    cluster: Cluster, role: str, workloads: list[dict[str, Any]], seconds: int
) -> Iterator[None]:
    """
    Args:
        cluster: the cluster.
        role: the role id.
        workloads: the Deployments to stop.
        seconds: how long a pod may take to end or to start.

    Raises:
        LateError: an app did not come back after the block.
        BackupError: an app did not stop, or the block failed. It names an app
            that did not come back as well.
    """
    if not workloads:
        yield
        return
    try:
        stop(cluster, role, workloads, BACKUP_MARK, seconds)
        yield
    except BackupError as exc:
        try:
            start(cluster, role, BACKUP_MARK, seconds)
        except BackupError as late:
            raise BackupError(f"{exc}; {late}") from exc
        raise
    except BaseException:
        start(cluster, role, BACKUP_MARK, seconds)
        raise
    try:
        start(cluster, role, BACKUP_MARK, seconds)
    except BackupError as exc:
        raise LateError(str(exc)) from exc


class Backup:
    """
    Args:
        cluster: the cluster.
        settings: what the deploy gave.
        generation: the backup that is written.
        say: takes a line for the journal.
    """

    def __init__(
        self,
        cluster: Cluster,
        settings: Settings,
        generation: Generation,
        say: Callable[[str], Any],
    ) -> None:
        self.cluster = cluster
        self.settings = settings
        self.generation = generation
        self.say = say
        self.engines: set[tuple[str, str]] = set()
        self.broken: dict[tuple[str, str], str] = {}
        self.seen: set[Central] = set()

    def keep(self, what: str, save: Callable[..., dict[str, Any]], *given: Any) -> None:
        """
        Args:
            what: the volume, as the manifest names it.
            save: saves it and returns what the manifest says.
            given: its arguments.
        """
        try:
            self.cluster.check_account(self.settings.start_seconds)
            self.generation.volumes[what] = save(*given)
        except (OSError, BackupError) as exc:
            self.fail(what, str(exc))
            return
        self.say(f"saved {what}: {self.generation.volumes[what]}")

    def fail(self, what: str, why: str) -> None:
        self.generation.failed[what] = named(why)
        self.say(f"FAILED {what}: {named(why)}")

    def strays(self) -> None:
        documents = map(written, self.generation.repository.generations())
        newest = next(filter(None, documents), {})
        listed = {app.role for app in self.settings.apps}
        lacked = {**newest.get("left_out", {}), **newest.get("failed", {})}
        known = {
            what.partition("/")[0] for what in (*newest.get("volumes", {}), *lacked)
        }
        for role in sorted(known - listed):
            try:
                is_running = self.cluster.has_namespace(role)
            except LostError as exc:
                self.say(f"dropped {role}: it is no longer in the inventory, and {exc}")
                continue
            except BackupError as exc:
                self.fail(role, str(exc))
                continue
            if is_running and lacked.get(role) == STRAY:
                self.generation.left_out[role] = STRAY
            elif is_running:
                self.fail(role, STRAY)

    def skip(self, role: str) -> None:
        """
        Args:
            role: a role without a namespace.

        Raises:
            BackupError: an older generation holds data of it.
        """
        older = self.generation.repository.generations()
        if any((path / role).is_dir() for path in older):
            raise BackupError("the cluster lost its namespace")
        self.generation.left_out[role] = ABSENT

    def saved_before(self, role: str) -> dict[str, str]:
        """
        Args:
            role: the role id.

        Returns:
            Its claims that an older generation holds. Each with the reason why
            the newest one that knows the claim lacks it, empty when it does not.
        """
        known, held = {}, set()
        for path in self.generation.repository.generations():
            saved = {claim.name: "" for claim in path.glob(f"{role}/*")}
            known = {**missing(path, role), **saved, **known}
            held |= {*saved}
        return {claim: known[claim] for claim in sorted(held)}

    def lose(self, role: str, gone: Iterable[str], before: Mapping[str, str]) -> None:
        """
        Args:
            role: the role id.
            gone: its claims that the cluster has no more.
            before: what ``saved_before`` says about the role. A loss fails one
                run, and what was left out on purpose is none.
        """
        for claim in sorted(gone):
            what = f"{role}/{claim}"
            if before[claim] == LOST:
                self.generation.left_out[what] = LOST
            elif before[claim] not in (BY_META, BY_SERVICE, BY_OPERATOR):
                self.fail(what, LOST)

    def copies(
        self, app: App, workloads: list[dict[str, Any]], before: Mapping[str, str]
    ) -> list[str]:
        """
        Args:
            app: the role to save.
            workloads: its Deployments.
            before: what ``saved_before`` says about it.

        Returns:
            The claims that are copied as files. What is left out and what the
            cluster lost is written down. The files of an engine that runs on
            several servers are no backup of it, so ``rest`` looks after it.
        """
        role = app.role
        listed = self.cluster.listed(role, "persistentvolumeclaims")
        operated = {name_of(claim): operated_by(claim) for claim in listed}
        engines = {(role, engine) for engine in filter(None, operated.values())}
        self.engines |= engines
        dumped = {database.claim for database in app.central}
        gone = before.keys() - operated.keys() - dumped
        if engines:
            gone = {*itertools.filterfalse(is_database, gone)}
        self.lose(role, gone, before)
        found = []
        for claim in operated:
            why = (operated[claim] and BY_OPERATOR) or left_out(app, claim, workloads)
            if why:
                self.generation.left_out[f"{app.role}/{claim}"] = why
            elif claim not in app.dumps():
                found.append(claim)
        return found

    def held(self, role: str, engine: str) -> list[Any]:
        """
        Args:
            role: the role of a central engine.
            engine: the name the operator knows it by.

        Returns:
            Its databases, none as long as the engine is not deployed.

        Raises:
            BackupError: it does not say. Nobody waits for it a second time.
        """
        if (role, engine) in self.broken:
            raise BackupError(self.broken[role, engine])
        try:
            if not self.cluster.has_namespace(role):
                return []
            seconds = self.settings.start_seconds
            return databases_of(self.cluster, role, engine, seconds)
        except BackupError as exc:
            self.broken[role, engine] = str(exc)
            raise

    def central(
        self, app: App, workloads: list[dict[str, Any]], before: Mapping[str, str]
    ) -> list[Central]:
        """
        Args:
            app: the role to save.
            workloads: its Deployments.
            before: what ``saved_before`` says about it.

        Returns:
            Its databases in a central engine. One the engine does not tell
            about has failed. So has one it does not hold, in every run as long
            as the app needs it. Before the first deploy of the app it is only
            written down.
        """
        found = []
        for database in app.central:
            what = f"{app.role}/{database.claim}"
            try:
                held = self.held(database.role, database.cluster)
            except BackupError as exc:
                self.fail(what, str(exc))
                continue
            if database.name in held:
                found.append(database)
            elif database.claim in before:
                self.fail(what, LOST)
            elif workloads:
                self.fail(what, f"{ABSENT_DATABASE}, and the app is deployed")
            else:
                self.generation.left_out[what] = ABSENT_DATABASE
        return found

    def dump(self, role: str, database: Central) -> None:
        self.seen.add(database)
        given = (self.cluster, self.generation, role, database)
        self.keep(f"{role}/{database.claim}", save_database, *given)

    def rest(self) -> None:
        needed = {
            (database.role, database.cluster)
            for app in self.settings.apps
            for database in app.central
        }
        for role, engine in sorted(self.engines | needed):
            try:
                held = self.held(role, engine)
            except BackupError as exc:
                self.fail(f"{role}/{engine}", str(exc))
            else:
                self.rest_of(role, engine, held)

    def rest_of(self, role: str, engine: str, held: list[Any]) -> None:
        """
        Args:
            role: the role of a central engine.
            engine: the name the operator knows it by.
            held: its databases. Those that no app had dumped are dumped here.
        """
        odd = odd_names(held)
        if odd:
            self.fail(f"{role}/{engine}", f"no backup can use the names {odd}")
        there = [Central(role, engine, ENGINE, name) for name in held]
        for database in there:
            why = kept_by_nobody(role, database.name)
            if why:
                self.generation.left_out[f"{role}/{database.claim}"] = why
            elif database not in self.seen and database.name not in odd:
                self.dump(role, database)
        before = self.saved_before(role)
        gone = before.keys() - {database.claim for database in there}
        self.lose(role, filter(is_database, gone), before)

    def app(self, app: App) -> None:
        """
        Args:
            app: the role to save. What fails is written down, and the next
                volume follows.

        Raises:
            LateError: the app is saved, and does not run again.
            BackupError: nothing of the app can be saved, and it runs on.
        """
        role, cluster, settings = app.role, self.cluster, self.settings
        if not cluster.has_namespace(role):
            self.skip(role)
            return
        start(cluster, role, BACKUP_MARK, settings.start_seconds)
        workloads = cluster.listed(role, "deployments")
        held = [name_of(item) for item in workloads if mark_of(item, RESTORE_MARK)]
        if held:
            raise BackupError(
                f"a restore that did not finish holds {', '.join(held)}; run it again"
            )
        self.generation.repository.check_room(0)
        before = self.saved_before(role)
        copies = self.copies(app, workloads, before)
        central = self.central(app, workloads, before)
        stopping = to_stop(app, copies, workloads)
        with standing_still(cluster, role, stopping, settings.start_seconds):
            for database in app.databases:
                what = f"{role}/{database.claim}"
                given = (cluster, self.generation, role, database)
                self.keep(what, save_database, *given)
            for shared in central:
                self.dump(role, shared)
            for claim in copies:
                volume = Volume(role, claim, workloads)
                given = (cluster, self.generation, volume, settings)
                self.keep(f"{role}/{claim}", save_files, *given)


def back_up(cluster: Cluster, settings: Settings, say: Callable[[str], Any]) -> Path:
    """
    Args:
        cluster: the cluster.
        settings: what the deploy gave.
        say: takes a line for the journal.

    Returns:
        The finished generation.

    Raises:
        BackupError: a volume, a database or an app failed. What was saved is
            kept as a generation, unless nothing was.
    """
    repository = repository_of(settings)
    with repository.locked():
        generation = Generation(repository, f"{datetime.now(UTC):%Y%m%d%H%M%S}")
        try:
            backup = Backup(cluster, settings, generation, say)
            for app in settings.apps:
                try:
                    backup.app(app)
                except LateError as exc:
                    generation.late[app.role] = str(exc)
                    say(f"LATE {app.role}: {exc}")
                except BackupError as exc:
                    backup.fail(app.role, str(exc))
            backup.rest()
            backup.strays()
            for what, why in sorted(generation.left_out.items()):
                say(f"left out {what}: {why}")
            finished = generation.finish()
        except BaseException:
            generation.discard()
            raise
    if generation.failed:
        raise BackupError(
            f"{finished} lacks {', '.join(sorted(generation.failed))}; see above"
        )
    if generation.late:
        raise BackupError(
            f"{finished} is complete, but {', '.join(sorted(generation.late))} did "
            "not run again in time; see above"
        )
    return finished


def resume(cluster: Cluster, settings: Settings) -> list[str]:
    """
    Args:
        cluster: the cluster.
        settings: what the deploy gave.

    Returns:
        The apps that were still stopped. None while another run or a restore is
        at work, which looks after its own.

    Raises:
        BackupError: one of them did not come back.
    """
    found, problems = [], []
    seconds = settings.start_seconds
    try:
        with repository_of(settings).locked():
            for app in settings.apps:
                try:
                    if cluster.has_namespace(app.role):
                        sweep(cluster, app.role, seconds)
                        started = start(cluster, app.role, BACKUP_MARK, seconds)
                        found += [f"{app.role}/{name}" for name in started]
                except BackupError as exc:
                    problems.append(f"{app.role}: {exc}")
    except BusyError:
        return []
    if problems:
        raise BackupError("; ".join(problems))
    return found
