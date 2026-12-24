import argparse
import ctypes
import json
import os
import shutil
import signal
import subprocess
import time
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import NamedTuple


def run_command(command):
    """Run a shell command and return its output.

    Args:
        command: shell string; every call site passes either a static
            command or one built from Ansible-templated config, which is
            host-trusted and never user input.
    """
    print(command)
    output = (
        subprocess.check_output(command, shell=True).decode("utf-8").strip()  # noqa: S602
    )
    print(output)
    return output


def stop_containers(containers):
    container_list = " ".join(containers)
    print(f"Stopping containers {container_list}...")
    run_command(f"container stop {container_list}")


START_PAUSES = (0, 10, 30, 60, 120)


def start_containers(containers):
    container_list = " ".join(containers)
    print(f"Starting containers {container_list}...")
    for pause in START_PAUSES:
        try:
            run_command(f"container start {container_list}")
        except subprocess.CalledProcessError:
            # Exception: systemd sends its SIGTERM to every process of the unit, so it
            # also cuts off a start that this script itself protects from the signal.
            print(f"The start failed. The next try is in {pause} seconds.")
            time.sleep(pause)
        else:
            return
    run_command(f"container start {container_list}")


DATABASE_IMAGES = {
    "elasticsearch",
    "mariadb",
    "memcached",
    "mongo",
    "mysql",
    "openldap",
    "opensearch",
    "postgis",
    "postgres",
    "qdrant",
    "rabbitmq",
    "redis",
    "typesense",
    "valkey",
}


def is_database(image):
    """Tell whether an image reference names a database engine.

    Args:
        image: reference as the container's `.Config.Image` reports it, with
            optional registry, namespace, tag and digest; a locally built
            `<engine>_custom` image counts as its engine.
    """
    name = image.rsplit("/", 1)[-1].split("@")[0].split(":")[0]
    return name.removesuffix("_custom") in DATABASE_IMAGES


def get_volume_path(volume):
    return run_command(
        f"container volume inspect --format '{{{{ .Mountpoint }}}}' {volume}"
    )


def get_volume_users(volume):
    return run_command(f"container ps -q --filter volume={volume}").splitlines()


def get_projects():
    """Return each running container with its Compose project.

    Returns:
        Container id to project name, the newest container first; a container
        without a project counts as a project of its own.
    """
    lines = run_command(
        "container ps --format"
        " '{{.ID}} {{json (.Label \"com.docker.compose.project\")}}'"
    ).splitlines()
    pairs = [line.partition(" ") for line in lines]
    return {
        container: json.loads(project) or container for container, _, project in pairs
    }


def get_image(container):
    return run_command(
        f"container inspect --type container --format='{{{{.Config.Image}}}}' {container}"
    )


def has_healthcheck(container):
    result = run_command(
        f"container inspect --type container --format='{{{{json .State.Health}}}}' {container}"
    )
    return result not in ("null", "")


def get_health_status(container):
    return run_command(
        f"container inspect --type container --format='{{{{.State.Health.Status}}}}' {container}"
    )


def is_healthy(container):
    return not has_healthcheck(container) or get_health_status(container) == "healthy"


def is_deleted_by_a_stop(container):
    result = run_command(
        f"container inspect --type container --format='{{{{.HostConfig.AutoRemove}}}}' {container}"
    )
    return result == "true"


def has_container_with_database(containers):
    return any(is_database(get_image(container)) for container in containers)


def group_by_application(users, projects):
    """Group volumes whose containers have to stop together.

    Args:
        users: volume name to the running containers that mount it.
        projects: container id to its project, as `get_projects` returns it.

    Returns:
        One pair per application: all its running containers, and its part of
        `users`. Projects that mount the same volume count as one application.
    """
    groups = []
    for volume, containers in users.items():
        names = {projects[container] for container in containers}
        volumes = {volume: containers}
        for group in [group for group in groups if group[0] & names]:
            groups.remove(group)
            names |= group[0]
            volumes = group[1] | volumes
        groups.append((names, volumes))
    return [
        ([name for name, project in projects.items() if project in names], volumes)
        for names, volumes in groups
    ]


def get_applications(volumes):
    projects = get_projects()
    users = {}
    for volume in volumes:
        containers = [name for name in get_volume_users(volume) if name in projects]
        if containers:
            users[volume] = containers
        else:
            print(
                f"Skipped Volume {volume}. It does not belong to a running container."
            )
    return group_by_application(users, projects)


def get_healthy_applications(volumes):
    while True:
        # Exception: the list is read again after each wait, because somebody can
        # stop a container meanwhile, which then has to stay stopped.
        applications = get_applications(volumes)
        waiting = [
            container
            for _, users in applications
            for container in sorted(set().union(*users.values()))
            if not is_healthy(container)
        ]
        if not waiting:
            return applications
        print(f"Wait for containers {' '.join(waiting)} to be healthy...")
        time.sleep(5)


def get_mount_points(folder):
    lines = Path("/proc/self/mountinfo").read_text().splitlines()
    points = [line.split()[4] for line in lines]
    return [point for point in points if f"{point}/".startswith(f"{folder.resolve()}/")]


def refuse_mounts(folders):
    names = [f"/{folder.parent.name}/{folder.name}" for folder in folders]
    for table in Path("/proc").glob("[0-9]*/mountinfo"):
        with suppress(OSError):
            mounts = table.read_text()
            for name in names:
                if f"{name} " in mounts or f"{name}/" in mounts:
                    raise RuntimeError(f"{table} still uses {name}.")


class Move(NamedTuple):
    """One volume on its way to another disk.

    Args:
        volume: name of the volume.
        source: the folder Docker mounts.
        target: the folder on the other disk.
    """

    volume: str
    source: Path
    target: Path

    @property
    def partial(self):
        return self.target.with_name(f".{self.volume}.partial")

    @property
    def previous(self):
        return self.source.with_name(f"{self.source.name}.previous")

    @property
    def obstacles(self):
        return [
            *(
                f"{path} exists already"
                for path in (self.target, self.previous)
                if path.exists()
            ),
            *(f"a disk is mounted at {p}" for p in get_mount_points(self.source)),
        ]


RSYNC = "rsync -aHAX --numeric-ids --delete"


def refuse_difference(old, new, options=""):
    difference = run_command(
        f"{RSYNC} {options} --dry-run --itemize-changes {old}/ {new}/"
    )
    if difference:
        raise RuntimeError(f"The copy of {old} differs: {difference}")


def call_libc(name, *arguments):
    libc = ctypes.CDLL(None, use_errno=True)
    if getattr(libc, name)(*arguments):
        number = ctypes.get_errno()
        raise OSError(number, f"{name}{arguments}: {os.strerror(number)}")


def copy_volume(move):
    if move.partial.exists():
        shutil.rmtree(move.partial)
    move.partial.mkdir(parents=True)
    # Exception: a full or broken disk can report an error long after the write, and
    # only to a descriptor that was opened before it.
    disk = os.open(move.partial, os.O_RDONLY)
    try:
        run_command(f"{RSYNC} {move.source}/ {move.partial}/")
        call_libc("syncfs", disk)
    finally:
        os.close(disk)
    refuse_difference(move.source, move.partial, "--checksum")


def refuse_users(moves):
    for move in moves:
        containers = get_volume_users(move.volume)
        if containers:
            raise RuntimeError(
                f"Volume {move.volume} was used during its move by {containers}."
            )
    refuse_mounts(
        [move.previous if move.source.is_symlink() else move.source for move in moves]
    )


def exchange(first, second):
    """Swap two paths of one file system in a single step.

    Args:
        first: an existing path.
        second: an existing path on the same file system.
    """
    at_fdcwd, rename_exchange = -100, 2
    old, new = os.fsencode(first), os.fsencode(second)
    call_libc("renameat2", at_fdcwd, old, at_fdcwd, new, rename_exchange)


STOP_SIGNALS = (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)


def leave(number, _frame):
    raise SystemExit(128 + number)


@contextmanager
def interruptible():
    try:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, STOP_SIGNALS)
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_BLOCK, STOP_SIGNALS)


def switch_volumes(containers, moves):
    """Put each volume on its new copy, or leave all of them on the old one.

    Args:
        containers: the stopped containers of the application.
        moves: one `Move` per volume, each with a compared copy.
    """
    placed = []
    try:
        for move in moves:
            move.partial.rename(move.target)
            placed.append(move)
        os.sync()
        refuse_users(moves)
        for move in moves:
            move.previous.unlink(missing_ok=True)
            move.previous.symlink_to(move.target)
            exchange(move.source, move.previous)
            print(f"Volume {move.volume} is on {move.target}.")
        os.sync()
        with interruptible():
            # Exception: somebody else can start a container just before the
            # exchange. It then writes to the old folder, unseen by Docker's list.
            stop_containers(containers)
            refuse_users(moves)
            for move in moves:
                refuse_difference(move.previous, move.target)
    except BaseException:
        for move in placed:
            if move.source.is_symlink():
                exchange(move.source, move.previous)
                print(f"{move.target} stays. A container can have written to it.")
            else:
                move.target.rename(move.partial)
            move.previous.unlink(missing_ok=True)
        raise


def keep_only_copies(moves):
    for move in moves:
        if move.partial.exists() and not move.source.exists():
            move.partial.rename(move.target)
            print(f"{move.source} is gone. {move.target} holds what was copied.")


def move_application(containers, moves):
    """Move all volumes of an application while it is stopped once.

    Args:
        containers: its running containers, the newest first.
        moves: one `Move` per volume.
    """
    signal.pthread_sigmask(signal.SIG_BLOCK, STOP_SIGNALS)
    try:
        try:
            with interruptible():
                stop_containers(containers)
                refuse_users(moves)
                for move in moves:
                    copy_volume(move)
            switch_volumes(containers, moves)
        except BaseException:
            keep_only_copies(moves)
            # Exception: Docker goes on with a stop whose client was ended by a
            # signal, and ignores a start until then. A second stop waits for it.
            with suppress(subprocess.CalledProcessError):
                stop_containers(containers)
            raise
        finally:
            start_containers(containers[::-1])
        for move in moves:
            refuse_mounts([move.previous])
            shutil.rmtree(move.previous)
    finally:
        for move in moves:
            if move.partial.exists() and move.source.exists():
                shutil.rmtree(move.partial)
        signal.pthread_sigmask(signal.SIG_UNBLOCK, STOP_SIGNALS)


def get_movable_volumes():
    volumes = {}
    for volume in run_command("container volume ls -q").splitlines():
        path = Path(get_volume_path(volume))
        if not path.is_symlink():
            if str(path.resolve()) in get_mount_points(path):
                print(f"Skipped Volume {volume}. {path} is a disk of its own.")
            else:
                volumes[volume] = path
            continue
        print(f"Skipped Volume {volume}. The storage path {path} is a symbolic link.")
        previous = Move(volume, path, path).previous
        if previous.exists():
            print(f"{previous} is an old copy of it. Look at it, then delete it.")
    return volumes


def plan_moves(users, paths, rapid_storage_path, mass_storage_path):
    """Choose the disk of each volume of an application.

    Args:
        users: volume name to the running containers that mount it.
        paths: volume name to the folder Docker mounts.
        rapid_storage_path: the SSD, for volumes that a database uses.
        mass_storage_path: the HDD, for all others.
    """
    moves = []
    for volume, containers in users.items():
        rapid = has_container_with_database(containers)
        storage = rapid_storage_path if rapid else mass_storage_path
        target = Path(storage) / "data" / "docker" / "volumes" / volume
        moves.append(Move(volume, paths[volume], target))
    return moves


def main():
    parser = argparse.ArgumentParser(
        description="Migrate Docker volumes to SSD or HDD based on container image."
    )
    parser.add_argument(
        "--rapid-storage-path", type=str, required=True, help="Path to the SSD storage"
    )
    parser.add_argument(
        "--mass-storage-path", type=str, required=True, help="Path to the HDD storage"
    )
    args = parser.parse_args()

    for number in STOP_SIGNALS:
        signal.signal(number, leave)

    paths = get_movable_volumes()
    refused = []
    for _, planned in get_applications(paths):
        for containers, users in get_healthy_applications(planned):
            moves = plan_moves(
                users, paths, args.rapid_storage_path, args.mass_storage_path
            )
            obstacles = [reason for move in moves for reason in move.obstacles]
            obstacles += [
                f"container {container} is deleted by a stop"
                for container in containers
                if is_deleted_by_a_stop(container)
            ]
            if not obstacles:
                move_application(containers, moves)
            refused += obstacles

    if refused:
        raise SystemExit(f"Not moved, and not stopped: {'; '.join(refused)}.")
    print("Operation completed.")


if __name__ == "__main__":
    main()
