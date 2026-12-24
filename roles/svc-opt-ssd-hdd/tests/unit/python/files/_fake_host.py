import json
import shlex
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch


def read_tree(folder):
    """
    Args:
        folder: a folder, or a symbolic link to one.

    Returns:
        Its files, relative path to text.
    """
    root = Path(folder)
    return {
        str(path.relative_to(root)): path.read_text()  # nocheck: cache-read tempdir
        for path in sorted(root.rglob("*"))  # nocheck: project-walk tempdir host
        if path.is_file()
    }


class FakeHost:
    """Answers the commands of the storage optimizer from folders and a dict.

    Args:
        root: an empty folder that becomes the host's file system.
        containers: container id to its `project`, `image` and `volumes`, the
            newest first, as `container ps` lists them. Optional are
            `auto_remove` and `health`, the states it reports one by one.
    """

    def __init__(self, root, containers):
        self.docker = Path(root) / "docker"
        self.rapid = Path(root) / "ssd"
        self.mass = Path(root) / "hdd"
        self.rapid.mkdir()
        self.mass.mkdir()
        self.containers = containers
        self.running = list(containers)
        self.events = []
        self.seen_at_start = []
        self.on_copy = None
        self.on_recheck = None
        self.on_wait = None
        self.on_stop = None
        self.on_start = None
        self.volumes = {
            volume: {f"{volume}-a": "first", f"{volume}-b": "second"}
            for container in containers.values()
            for volume in container["volumes"]
        }
        for volume, files in self.volumes.items():
            self.data(volume).mkdir(parents=True)
            for name, text in files.items():
                (self.data(volume) / name).write_text(text)

    def data(self, volume):
        return self.docker / volume / "_data"

    def moved(self, storage, volume):
        return storage / "data" / "docker" / "volumes" / volume

    def arguments(self):
        return [
            "script.py",
            "--rapid-storage-path",
            str(self.rapid),
            "--mass-storage-path",
            str(self.mass),
        ]

    def wait(self, _seconds):
        if self.on_wait:
            self.on_wait()

    def answer(self, command, **_options):
        program, *arguments = shlex.split(command)
        reply = {"container": self._container, "rsync": self._rsync}
        return (reply[program](arguments) or "").encode()

    def _container(self, arguments):
        action, *rest = arguments
        if action == "volume":
            if rest[0] == "ls":
                return "\n".join(sorted(self.volumes))
            return str(self.data(rest[-1]))
        if action == "ps":
            return self._ps(rest)
        if action == "inspect":
            container = self.containers[rest[-1]]
            if "Image" in " ".join(rest):
                return container["image"]
            if "AutoRemove" in " ".join(rest):
                return json.dumps(container.get("auto_remove", False))
            if "Health.Status" in " ".join(rest):
                return container["health"].pop(0)
            return json.dumps(container.get("health"))
        return {"stop": self._stop, "start": self._start}[action](rest)

    def _ps(self, arguments):
        if "--filter" in arguments:
            volume = arguments[-1].removeprefix("volume=")
            return "\n".join(
                name
                for name in self.running
                if volume in self.containers[name]["volumes"]
            )
        written = json.dumps if "{{json" in arguments[-1] else str
        return "\n".join(
            f"{name} {written(self.containers[name]['project'])}"
            for name in self.running
        )

    def _stop(self, names):
        if not {*names} & {*self.running}:
            return
        self.events.append(f"stop {' '.join(names)}")
        if self.on_stop:
            self.on_stop()
        self.running = [name for name in self.running if name not in names]

    def _start(self, names):
        self.events.append(f"start {' '.join(names)}")
        if self.on_start:
            self.on_start()
        self.running = [
            name for name in self.containers if name in {*self.running, *names}
        ]
        self.seen_at_start.append(
            {
                volume: read_tree(self.data(volume))
                for name in names
                for volume in self.containers[name]["volumes"]
            }
        )

    def _rsync(self, arguments):
        *options, source, target = arguments
        source, target = Path(source), Path(target)
        if "--dry-run" in options:
            step = "compare" if target.name.endswith(".partial") else "recheck"
            self.events.append(f"{step} {source.parent.name}")
            if step == "recheck" and self.on_recheck:
                self.on_recheck(source.parent.name)
            seen = str if "--checksum" in options else len
            old, new = (
                {name: seen(text) for name, text in read_tree(tree).items()}
                for tree in (source, target)
            )
            same = old == new
            return "" if same else ">fc.t...... changed"
        self.events.append(f"copy {source.parent.name}")
        if "--delete" in options:
            for name in set(read_tree(target)) - set(read_tree(source)):
                (target / name).unlink()
        for number, name in enumerate(read_tree(source)):
            if self.on_copy:
                self.on_copy(source.parent.name, number, target)
            shutil.copy2(source / name, target / name)
            if "--remove-source-files" in options:
                (source / name).unlink()
        return ""


def planted_mounts(root, point):
    """
    Args:
        root: the mounted folder within its file system.
        point: where it is mounted.

    Returns:
        A patch that puts this one mount into every `mountinfo` file.
    """
    real = Path.read_text
    line = f"36 35 98:0 {root} {point} rw - ext4 /dev/sda1 rw"

    def read(path, *arguments, **options):
        if path.name == "mountinfo":
            return line
        return real(path, *arguments, **options)

    return patch.object(Path, "read_text", read)


def broken_disk(volume, after):
    """
    Args:
        volume: the volume whose copy fails.
        after: the number of files that arrive before.

    Returns:
        An `on_copy` hook that fails the way `rsync` does on a full disk.
    """

    def fail(name, number, _target):
        if (name, number) == (volume, after):
            raise subprocess.CalledProcessError(11, "rsync")

    return fail
