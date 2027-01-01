from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
from typing import TYPE_CHECKING

from utils import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

SCRIPTS = PROJECT_ROOT / "roles/svc-db-redis/files/shell/kubernetes"
ADDRESSES = ("127.0.0.11", "127.0.0.12", "127.0.0.13")
PASSWORD = "a" * 64
PROGRAMS = ("redis", "keeper", "sentinel")
CONF = """\
dir {folder}
bind {address}
user default on >{password} ~* &* +@all
user sentinel on >{password} allchannels +multi +exec +slaveof +replicaof +ping +subscribe +publish +config|rewrite +role +info +client|setname +client|kill +script|kill +config|set +client|pause
user replica on >{password} -@all +psync +replconf +ping
masteruser replica
masterauth {password}
appendonly yes
min-replicas-to-write 1
min-replicas-max-lag 3
"""


def free_port() -> int:
    with socket.socket() as found:
        found.bind((ADDRESSES[0], 0))
        return found.getsockname()[1]


class Instance:
    """
    Args:
        folder: the volume of the instance.
        ordinal: its number.
        ports: the ports of Redis and of the Sentinels.
    """

    def __init__(self, folder: Path, ordinal: int, ports: tuple[int, int]) -> None:
        self.folder = folder
        self.address = ADDRESSES[ordinal]
        self.port, self.sentinel_port = ports
        self.running: dict[str, subprocess.Popen[bytes]] = {}
        self.password_file = folder.parent / "password"
        self.password_file.write_text(PASSWORD)
        self.conf = folder.parent / f"redis-{ordinal}.conf"
        self.log = folder.parent / f"log-{ordinal}"
        self.env = {
            **os.environ,
            "SCRIPTS": str(SCRIPTS),
            "INSTANCES": " ".join(ADDRESSES),
            "ORDINAL": str(ordinal),
            "OWN_ADDRESS": self.address,
            "REDIS_PORT": str(self.port),
            "SENTINEL_PORT": str(self.sentinel_port),
            "MASTER_NAME": "redis",
            "SENTINEL_USER": "sentinel",
            "PASSWORD_FILE": str(self.password_file),
            "ANSWER_SECONDS": "2",
            "INTERVAL_SECONDS": "1",
            "PATIENCE": "5",
            "SILENCE_SECONDS": "15",
            "QUORUM": "2",
            "REDIS_CONF": str(self.conf),
            "COMPLETE_FILE": str(folder / "complete"),
            "HEARD_FILE": str(folder / "heard"),
            "SENTINEL_CONF": str(folder / "sentinel/sentinel.conf"),
            "DOWN_AFTER_MS": "2000",
            "FAILOVER_MS": "4000",
            "PARALLEL_SYNCS": "1",
            "LEAVE_SECONDS": "15",
            "LEAVE_TRIES": "5",
            "PAUSE_MS": "5000",
        }

    def start(self, *programs: str) -> None:
        self.folder.mkdir(exist_ok=True)
        self.conf.write_text(
            CONF.format(folder=self.folder, address=self.address, password=PASSWORD)
        )
        for name in programs or PROGRAMS:
            more = ["--bind", self.address] if name == "sentinel" else []
            with self.log.open("ab") as log:
                self.running[name] = subprocess.Popen(
                    ["/bin/sh", str(SCRIPTS / f"{name}.sh"), *more],
                    env=self.env,
                    stdout=log,
                    stderr=log,
                    start_new_session=True,
                )

    def revive(self) -> None:
        """Starts each program again that ended by itself, as a node does."""
        for name, process in list(self.running.items()):
            if process.poll() is not None:
                self.start(name)

    def signal(self, number: int) -> None:
        for process in self.running.values():
            if process.poll() is None:
                os.killpg(process.pid, number)

    def kill(self) -> None:
        self.signal(signal.SIGKILL)
        for process in self.running.values():
            process.wait()
        self.running.clear()

    def lose_disk(self) -> None:
        shutil.rmtree(self.folder)

    def lose_data(self) -> None:
        shutil.rmtree(self.folder / "appendonlydir")
        (self.folder / "complete").unlink()

    def run(self, script: str) -> int:
        return subprocess.run(
            ["/bin/sh", str(SCRIPTS / script)],
            env=self.env,
            check=False,
            timeout=30,
        ).returncode

    def ask(self, *words: str, port: int = 0) -> str:
        login = "" if port else "default "
        done = subprocess.run(
            [
                "redis-cli",
                "-h",
                self.address,
                "-p",
                str(port or self.port),
                "--raw",
            ],
            input=f"AUTH {login}{PASSWORD}\n{' '.join(words)}\n",
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        return done.stdout.partition("\n")[2].strip()

    def connect(self) -> socket.socket:
        """
        Returns:
            A connection that is signed in as the apps are. What it sends to an
            instance that hangs is done as soon as the instance goes on.
        """
        found = socket.create_connection((self.address, self.port), timeout=5)
        found.sendall(f"AUTH default {PASSWORD}\n".encode())
        found.recv(64)
        return found

    def field(self, name: str) -> str:
        """
        Returns:
            One field of its state, empty while it does not answer.
        """
        try:
            lines = self.ask("INFO", "everything").splitlines()
        except subprocess.TimeoutExpired:
            return ""
        found = dict(line.partition(":")[::2] for line in lines)
        return found.get(name, "").strip()


class Cluster:
    """
    Args:
        folder: where the volumes and the logs of the three instances are.
    """

    def __init__(self, folder: Path) -> None:
        ports = free_port(), free_port()
        self.instances = [
            Instance(folder / f"volume-{ordinal}", ordinal, ports)
            for ordinal in range(len(ADDRESSES))
        ]

    def start(self) -> None:
        for instance in self.instances:
            instance.start()

    def kill(self) -> None:
        for instance in self.instances:
            instance.signal(signal.SIGCONT)
        for instance in self.instances:
            instance.kill()

    def writers(self) -> list[Instance]:
        return [item for item in self.instances if item.field("role") == "master"]

    def able(self, among: Iterable[Instance] | None = None) -> Instance | None:
        """
        Returns:
            The writer that takes writes, None while there is none.
        """
        for item in among or self.instances:
            if item.field("role") == "master":
                good = item.field("min_slaves_good_slaves")
                if good not in ("", "0"):
                    return item
        return None

    def logs(self) -> str:
        return "\n".join(
            f"--- {item.address}\n{item.log.read_text()[-3000:]}"  # nocheck: cache-read  grows
            for item in self.instances
            if item.log.exists()
        )
