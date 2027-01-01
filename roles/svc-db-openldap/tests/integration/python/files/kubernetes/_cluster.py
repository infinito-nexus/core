from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

from tests.utils.wait import within
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.db.openldap_cluster import server_settings
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.roles.openldap_ha import ROOT_PEERCRED

FILES = PROJECT_ROOT / "roles/svc-db-openldap/files"
SCRIPTS = FILES / "shell/kubernetes"
SERVICES = load_yaml_any(str(FILES.parent / ROLE_FILE_META_SERVICES))
SEND_SECONDS = SERVICES["openldap"]["cluster"]["send_seconds"]
SEND_BUFFER = SERVICES["openldap"]["cluster"]["send_buffer"]
BACKUP = PROJECT_ROOT / "roles/svc-bkp-kubernetes-2-local/files/shell/pod"
STUBS = Path(__file__).resolve().parent / "fixtures"
ADDRESSES = ("127.0.0.21", "127.0.0.22", "127.0.0.23")
NAMES = ("openldap-0", "openldap-1", "openldap-2")
PASSWORDS = {"root_password": "r" * 32, "replica_password": "s" * 32}
SUFFIX = "dc=infinito,dc=example"
ADMINISTRATOR = f"cn=administrator,{SUFFIX}"
TREE = {
    "suffix": SUFFIX,
    "root_dn": ADMINISTRATOR,
    "schemas": [],
    "uid_max_length": 64,
    "editor_group_dns": [f"cn=editors,{SUFFIX}"],
}
PROGRAMS = (
    "slapd",
    "slapadd",
    "slapcat",
    "ldapadd",
    "ldapmodify",
    "ldapsearch",
    "ldapwhoami",
    "unshare",
)
OWN_FOLDER = 'mount -t tmpfs none /run && mkdir /run/slapd && mount --bind "$0" /run/slapd && exec "$@"'
NEW = ["unshare", "--user", "--map-root-user", "--mount", "/bin/sh", "-c", OWN_FOLDER]


def is_missing_a_program() -> bool:
    if not all(map(shutil.which, PROGRAMS)):
        return True
    tried = [*NEW, "/run", "true"]
    return subprocess.run(tried, capture_output=True, check=False).returncode != 0


def free_port() -> int:
    with socket.socket() as found:
        found.bind((ADDRESSES[0], 0))
        return found.getsockname()[1]


def tree(users: int) -> bytes:
    """
    Args:
        users: how many users the directory has.

    Returns:
        Its entries as a dump has them. The one group stands before the users
        that belong to it.
    """
    entries = [
        (
            f"dn: {SUFFIX}\nobjectClass: dcObject\nobjectClass: organization\n"
            "dc: infinito\no: infinito"
        ),
        f"dn: ou=users,{SUFFIX}\nobjectClass: organizationalUnit\nou: users",
        f"dn: cn=all,{SUFFIX}\nobjectClass: groupOfNames\ncn: all\n"
        + "\n".join(f"member: uid=u{n},ou=users,{SUFFIX}" for n in range(users)),
    ]
    entries += [
        f"dn: uid=u{n},ou=users,{SUFFIX}\nobjectClass: inetOrgPerson\n"
        f"uid: u{n}\ncn: User {n}\nsn: {n}\nuserPassword: secret{n}\n"
        f"memberOf: cn=all,{SUFFIX}"
        for n in range(users)
    ]
    return ("\n\n".join(entries) + "\n").encode()


class Instance:
    """
    Args:
        folder: where everything of the instance is.
        ordinal: its number.
        port: the port of all instances.
    """

    def __init__(self, folder: Path, ordinal: int, port: int) -> None:
        self.address, self.port = ADDRESSES[ordinal], port
        self.data, self.run_folder = folder / f"data-{ordinal}", folder / f"r{ordinal}"
        self.log = folder / f"log-{ordinal}"
        self.data.mkdir()
        self.run_folder.mkdir()
        self.running: subprocess.Popen[bytes] | None = None
        secrets = folder / "secrets"
        secrets.mkdir(exist_ok=True)
        for name, text in PASSWORDS.items():
            (secrets / name).write_text(text)
        (secrets / f"{NAMES[ordinal]}.ldif").write_text(
            server_settings(
                TREE,
                NAMES[ordinal],
                NAMES,
                port=port,
                folder=str(self.data),
                owner=ROOT_PEERCRED,
                send_seconds=SEND_SECONDS,
                send_buffer=SEND_BUFFER,
            )
        )
        self.programs = folder / "programs"
        if not self.programs.exists():
            self.programs.mkdir()
            for source in (*SCRIPTS.iterdir(), *(FILES / "ldif/kubernetes").iterdir()):
                shutil.copy(source, self.programs)
        self.env = {
            **os.environ,
            "PATH": f"{STUBS}:{os.environ['PATH']}",
            "SCRIPTS": str(self.programs),
            "INSTANCES": " ".join(ADDRESSES),
            "ORDINAL": str(ordinal),
            "OWN_ADDRESS": self.address,
            "CLUSTER": "openldap",
            "DATA_FOLDER": str(self.data),
            "RUN_FOLDER": "/run/slapd",
            "SECRETS": str(secrets),
            "SUFFIX": SUFFIX,
            "INSTANCE_PORT": str(port),
            "ANSWER_SECONDS": "2",
            "LOG_LEVEL": "sync,stats",
            "OPEN_FILES": "1024",
            "LEAVE_SECONDS": "8",
        }

    def _inside(self, script: str) -> list[str]:
        return [*NEW, str(self.run_folder), "/bin/bash", str(self.programs / script)]

    def dump(self) -> bytes:
        """
        Returns:
            What the backup reads from it while it runs.
        """
        program = BACKUP / "dump/central/openldap.sh"
        return subprocess.run(
            [*NEW, str(self.run_folder), "/bin/bash", str(program), "directory"],
            env=self.env,
            capture_output=True,
            check=True,
            timeout=60,
        ).stdout

    def start(self, generation: str, *, is_writer: bool = False) -> None:
        env = {
            **self.env,
            "GENERATION": generation,
            "STUB_WRITES": "yes" if is_writer else "",
        }
        with self.log.open("ab") as log:
            self.running = subprocess.Popen(
                self._inside("openldap.sh"),
                env=env,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )

    def signal(self, number: int) -> None:
        if self.running is not None:
            os.killpg(self.running.pid, number)

    def _signal_one(self, words: str, number: int) -> None:
        group = str(self.running.pid)
        subprocess.run(
            ["pkill", f"--signal={number}", f"--pgroup={group}", "--full", words],
            check=True,
        )

    def hang(self) -> None:
        """Its server does nothing any more, while everything around it runs."""
        self._signal_one("slapd.d -d", signal.SIGSTOP)

    def lose_elector(self) -> None:
        self._signal_one("infinito_elector", signal.SIGKILL)

    def ask_to_leave(self) -> None:
        """Tell the first program alone, as the kubelet does."""
        if self.running is not None:
            self.running.terminate()

    def has_ended(self) -> bool:
        return self.running is None or self.running.poll() is not None

    def end(self) -> None:
        if not self.has_ended():
            self.signal(signal.SIGKILL)
        if self.running is not None:
            self.running.wait(timeout=30)
            self.running = None
        assert within(10, lambda: not self.is_open())

    def load(
        self, generation: str, entries: bytes, checksum: str = "", current: str = ""
    ) -> subprocess.CompletedProcess[bytes]:
        digest = checksum or hashlib.sha256(entries).hexdigest()
        return subprocess.run(
            [*self._inside("load.sh"), generation, digest],
            env={**self.env, "GENERATION": current},
            input=entries,
            capture_output=True,
            check=False,
            timeout=60,
        )

    def is_open(self) -> bool:
        with socket.socket() as found:
            found.settimeout(1)
            return found.connect_ex((self.address, self.port)) == 0

    def complete(self) -> list[str]:
        done = subprocess.run(
            ["/bin/bash", str(self.programs / "state.sh")],
            env={**self.env, "GENERATION": ""},
            capture_output=True,
            text=True,
            check=True,
        )
        *names, end = done.stdout.split()
        assert end == "end"
        return names

    def lose_disk(self) -> None:
        shutil.rmtree(self.data)
        self.data.mkdir()

    def _call(self, program: str, *words: str, given: str = "", url: str = "") -> str:
        done = subprocess.run(
            [
                program,
                "-x",
                *("-H", url or f"ldap://{self.address}:{self.port}"),
                *("-D", ADMINISTRATOR, "-w", PASSWORDS["root_password"]),
                *words,
            ],
            input=given,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        return done.stdout if done.returncode == 0 else ""

    def entries(self) -> list[str]:
        """
        Returns:
            Every entry with all it holds, ``memberOf`` among it.
        """
        said = self._call(
            "ldapsearch",
            "-LLL",
            *("-o", "ldif-wrap=no", "-b", SUFFIX),
            *("(objectClass=*)", "*", "memberOf", "entryCSN"),
        )
        found = [sorted(entry.splitlines()) for entry in said.strip().split("\n\n")]
        return sorted("\n".join(entry) for entry in found if entry)

    def add_large(self, count: int, size: int) -> bool:
        """
        Args:
            count: how many entries.
            size: the length of each.

        Returns:
            Whether it took them all.
        """
        text = "x" * size
        entries = "\n".join(
            f"dn: ou=large{n},{SUFFIX}\nchangetype: add\nobjectClass: organizationalUnit\n"
            f"ou: large{n}\ndescription: {text}\n"
            for n in range(count)
        )
        return bool(self._call("ldapmodify", given=entries))

    def large(self, url: str) -> int:
        """
        Args:
            url: the way to this instance.

        Returns:
            How many large entries arrive there, 0 if the answer breaks off.
        """
        said = self._call(
            "ldapsearch", "-LLL", "-b", SUFFIX, "(description=*)", url=url
        )
        return said.count("dn: ou=large")

    def close_writes(self, seconds: int) -> bool:
        """
        Args:
            seconds: how long the change may take.

        Returns:
            Whether the server takes no write any more.
        """
        words = ("ldapmodify", "-Q", "-Y", "EXTERNAL", "-H", "ldapi:///", "-f")
        done = subprocess.run(
            [
                *(*NEW, str(self.run_folder), "timeout", str(seconds)),
                *(*words, str(self.programs / "close_writes.ldif")),
            ],
            env=self.env,
            capture_output=True,
            check=False,
        )
        return done.returncode == 0

    def add(self, name: str) -> bool:
        entry = f"dn: ou={name},{SUFFIX}\nchangetype: add\nobjectClass: organizationalUnit\nou: {name}\n"
        return bool(self._call("ldapmodify", given=entry))


class SlowPath:
    """
    A way to an instance that takes a little all the time, and everything later.

    Args:
        instance: where it leads to.
        seconds: how long it is slow.
    """

    CHUNK, PAUSE = 4096, 0.02

    def __init__(self, instance: Instance, seconds: float) -> None:
        self.door = socket.create_server((ADDRESSES[0], 0))
        self.url = f"ldap://{ADDRESSES[0]}:{self.door.getsockname()[1]}"
        self.server = socket.socket()
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2 * self.CHUNK)
        self.server.connect((instance.address, instance.port))
        self.ends = time.monotonic() + seconds
        threading.Thread(target=self._lead, daemon=True).start()

    def _lead(self) -> None:
        client, _ = self.door.accept()
        with client, self.server:
            asks = threading.Thread(target=self._ask, args=(client,), daemon=True)
            asks.start()
            while text := self.server.recv(self.CHUNK):
                client.sendall(text)
                if time.monotonic() < self.ends:
                    time.sleep(self.PAUSE)

    def _ask(self, client: socket.socket) -> None:
        with contextlib.suppress(OSError):
            while text := client.recv(self.CHUNK):
                self.server.sendall(text)


class Cluster:
    def __init__(self, folder: Path) -> None:
        port = free_port()
        self.instances = [Instance(folder, ordinal, port) for ordinal in range(3)]

    def kill(self) -> None:
        for instance in self.instances:
            instance.end()

    def logs(self) -> str:
        said = []
        for item in self.instances:
            if item.log.exists():
                log = item.log.read_bytes()  # nocheck: cache-read  it grows
                said += [f"--- {item.address}", log[-2500:].decode(errors="replace")]
        return "\n".join(said)
