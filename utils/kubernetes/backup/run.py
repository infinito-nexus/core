from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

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
from utils.kubernetes.backup.workloads import (
    BACKUP_MARK,
    RESTORE_MARK,
    mark_of,
    mounting,
    name_of,
    start,
    stop,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator
    from pathlib import Path

    from utils.kubernetes.backup.cluster import Cluster
    from utils.kubernetes.backup.settings import App, Settings

BY_META = "its role declares backup: false in meta/volumes.yml"
BY_SERVICE = "only services that declare backup.disabled mount it"
ABSENT = "the cluster has no namespace for it yet"
STRAY = "it is no longer in the inventory, and still runs in the cluster"


def missing(generation: Path, role: str) -> dict[str, str]:
    """
    Args:
        generation: the folder of a generation.
        role: the role id.

    Returns:
        Why it lacks a claim of the role, for each it names. None when its
        manifest cannot be read any more.
    """
    start_of = f"{role}/"
    document = written(generation)
    return {
        what.removeprefix(start_of): why
        for part in ("failed", "left_out")
        for what, why in document.get(part, {}).items()
        if what.startswith(start_of)
    }


def left_out(app: App, claim: str, workloads: list[dict[str, Any]]) -> str:
    """
    Args:
        app: the role.
        claim: one of its claims.
        workloads: its Deployments.

    Returns:
        Why the claim is not saved, empty when it is.
    """
    if claim in app.left_out:
        return BY_META
    services = {name_of(workload) for workload, _ in mounting(workloads, claim)}
    return BY_SERVICE if services and services <= app.unsaved else ""


def to_stop(
    app: App, claims: Iterable[str], workloads: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """
    Args:
        app: the role.
        claims: the claims that are copied as files.
        workloads: its Deployments.

    Returns:
        The Deployments that stand still meanwhile. The whole app stops as soon
        as one volume needs it, except a database, which answers for its dump.
    """
    stays = app.running | {database.service for database in app.databases}
    writers = {
        name_of(workload)
        for claim in claims
        for workload, _ in mounting(workloads, claim)
    }
    if writers <= stays:
        return []
    return [workload for workload in workloads if name_of(workload) not in stays]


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
        named = {**newest.get("left_out", {}), **newest.get("failed", {})}
        known = {
            what.partition("/")[0] for what in (*newest.get("volumes", {}), *named)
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
            if is_running and named.get(role) == STRAY:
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

    def lose(self, what: str, before: str) -> None:
        """
        Args:
            what: a volume that the cluster has no more.
            before: why the newest generation that knows it lacks it. A loss
                fails one run, and what was left out on purpose is none.
        """
        if before == LOST:
            self.generation.left_out[what] = LOST
        elif before not in (BY_META, BY_SERVICE):
            self.fail(what, LOST)

    def copies(self, app: App, workloads: list[dict[str, Any]]) -> list[str]:
        """
        Args:
            app: the role to save.
            workloads: its Deployments.

        Returns:
            The claims that are copied as files. What is left out and what the
            cluster lost is written down.
        """
        listed = self.cluster.listed(app.role, "persistentvolumeclaims")
        claims = [name_of(claim) for claim in listed]
        for claim, before in self.saved_before(app.role).items():
            if claim not in claims:
                self.lose(f"{app.role}/{claim}", before)
        found = []
        for claim in claims:
            why = left_out(app, claim, workloads)
            if why:
                self.generation.left_out[f"{app.role}/{claim}"] = why
            elif claim not in app.dumps():
                found.append(claim)
        return found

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
        copies = self.copies(app, workloads)
        stopping = to_stop(app, copies, workloads)
        with standing_still(cluster, role, stopping, settings.start_seconds):
            for database in app.databases:
                what = f"{role}/{database.claim}"
                given = (cluster, self.generation, role, database)
                self.keep(what, save_database, *given)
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
