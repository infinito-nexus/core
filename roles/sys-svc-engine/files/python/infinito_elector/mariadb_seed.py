"""Seed an empty or diverged MariaDB instance from a healthy peer.

Args:
    request: ask the peers for a seed and print the donor; without one, leave
        the note that this instance is empty.
    request diverged: the same for an instance that still keeps its old copy,
        so it never says that it is empty.
    request founder [REVISION]: the same for the one instance that may create
        a new database. Exit code 5 allows it. While a peer is silent, the
        revision of the question is printed for the next round.
    alone: exit code 0 when every other instance says within ``ALONE_SECONDS``
        that it is empty, else 1.
    withdraw: take the word "empty" back; exit code 1 while it may still stand.
    attach DONOR: replicate the restored copy from its donor.

Returns:
    A request without a donor ends with exit code 75: ask again. Every other
    code but 0 and 5 is an error that asking again does not repair.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING

from .lock import EMPTY_NOTE_SECONDS, LockError, silent_peers

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from .lock import Note
    from .mariadb import MariaDBRole

BACKUP_DIR = "/tmp/infinito-reseed"  # noqa: S108 - mariadb-backup's scratch dir inside the container
BINLOG_INFO = "/var/lib/mysql/mariadb_backup_binlog_info"
TOKEN_WINDOW_SECONDS = 60
REQUEST_TIMEOUT_SECONDS = 5
EVERY_PEER_EMPTY_EXIT_CODE = 5
ASK_AGAIN_EXIT_CODE = 75
USAGE_EXIT_CODE = 64
ALONE_SECONDS = 45
ALONE_LOOK_SECONDS = 3


def token(secret: bytes, host: str, donor: str, address: str, stamp: int) -> str:
    """Sign a seed request.

    Args:
        secret: the shared seed secret.
        host: host id of the instance asking for a seed.
        donor: host id of the instance the token is valid for.
        address: where the asking instance receives the stream.
        stamp: request time in epoch seconds.
    """
    message = json.dumps(["seed", host, donor, address, stamp]).encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def verify(secret: bytes, request: object, now: float, donor: str) -> str | None:
    """Return the address to stream to when *request* is signed and fresh.

    Args:
        secret: the shared seed secret.
        request: the decoded JSON body.
        now: current epoch seconds.
        donor: host id of the verifying instance.
    """
    if not isinstance(request, dict):
        return None
    host, address, mac = (request.get(key) for key in ("host", "address", "token"))
    stamp = request.get("stamp")
    if not (
        isinstance(stamp, int)
        and all(isinstance(text, str) for text in (host, address, mac))
    ):
        return None
    if abs(now - stamp) > TOKEN_WINDOW_SECONDS:
        return None
    expected = token(secret, host, donor, address, stamp)
    return address if hmac.compare_digest(mac.encode(), expected.encode()) else None


def backup_argv(user: str, socket: str, *, replica: bool, pausing: bool) -> list[str]:
    """The ``mariadb-backup`` stream of the local instance.

    Args:
        user: local SQL user authenticated by ``unix_socket``.
        socket: the local server socket.
        replica: whether the donor is a replica, which records its slave position.
        pausing: whether a replica stops applying meanwhile. One that is sealed must
            not: the tool starts it again at the end, and it forgets what it received
            when it is sealed by then. Its log holds rows, so no temporary table of
            the writer is open on it.
    """
    argv = [
        "mariadb-backup",
        "--backup",
        "--stream=xbstream",
        f"--target-dir={BACKUP_DIR}",
        f"--user={user}",
        f"--socket={socket}",
    ]
    if replica:
        argv.append("--slave-info")
    if replica and pausing:
        argv.append("--safe-slave-backup")
    return argv


class Donor:
    """Answer ``POST /seed``: stream one backup at a time to the requesting peer.

    The stream goes to the address the requester signed. Its service name does
    not work: Swarm routes a virtual IP only to healthy tasks, and an instance
    waiting for its seed is not healthy yet. The source address of the request
    does not work either: behind a virtual IP it is Swarm's load balancer.

    Args:
        host_id: this instance's host id.
        role: the local instance, asked whether it may donate.
        secret_file: file holding the shared seed secret.
        seed_port: port the requesting instance receives the stream on.
        seed_relay: path of ``seed_relay.py`` in the image.
        user: local SQL user ``mariadb-backup`` connects as.
        socket: the local server socket.
        pausing: whether the instance stops applying while it is copied as a replica.
        popen: process factory, injectable for tests.
        clock: epoch seconds, injectable for tests.
    """

    def __init__(
        self,
        *,
        host_id: str,
        role: MariaDBRole,
        secret_file: str,
        seed_port: int,
        seed_relay: str,
        user: str,
        socket: str,
        pausing: bool,
        popen: Callable[..., subprocess.Popen] = subprocess.Popen,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._host_id = host_id
        self._role = role
        self._secret_file = secret_file
        self._port = seed_port
        self._relay = seed_relay
        self._user = user
        self._socket = socket
        self._pausing = pausing
        self._popen = popen
        self._clock = clock
        self._running: list[subprocess.Popen] = []
        self._receiver: str | None = None
        self._used: dict[str, int] = {}
        self._lock = threading.Lock()

    def handle(self, body: bytes) -> int:
        """Start a stream for a valid request.

        Args:
            body: the request body.

        Returns:
            202 when the stream started, 403 for an unsigned or stale request,
            409 while busy or when this instance may not donate, 400 on a
            malformed body.
        """
        try:
            request = json.loads(body or b"null")
        except ValueError:
            return 400
        with self._lock:
            return self._start(request)

    def receiver(self) -> str | None:
        """The host id of the instance that receives a copy now."""
        with self._lock:
            return self._receiver if self._is_giving() else None

    def _is_giving(self) -> bool:
        """Whether a copy is under way. A backup whose relay has ended is ended
        too: it may wait for a lock of the server for ever, and hold another one
        meanwhile."""
        if not self._running:
            return False
        backup, relay = self._running
        if relay.poll() is None:
            return True
        if backup.poll() is None:
            backup.kill()
            backup.wait()
        return False

    def _start(self, request: object) -> int:
        secret = Path(self._secret_file).read_bytes().strip()
        now = self._clock()
        address = verify(secret, request, now, self._host_id)
        if address is None:
            return 403
        self._used = {
            mac: stamp
            for mac, stamp in self._used.items()
            if abs(now - stamp) <= TOKEN_WINDOW_SECONDS
        }
        if request["token"] in self._used:
            return 403
        if self._is_giving():
            return 409
        kind = self._role.donor_kind()
        if kind is None or (kind == "writer" and request.get("replica_only")):
            return 409
        shutil.rmtree(BACKUP_DIR, ignore_errors=True)
        backup = self._popen(
            backup_argv(
                self._user,
                self._socket,
                replica=kind == "replica",
                pausing=self._pausing,
            ),
            stdout=subprocess.PIPE,
        )
        relay = self._popen(
            [
                "python3",
                self._relay,
                "send",
                address,
                str(self._port),
                self._secret_file,
            ],
            stdin=backup.stdout,
        )
        backup.stdout.close()
        self._running = [backup, relay]
        self._receiver = request["host"]
        self._used[request["token"]] = request["stamp"]
        return 202


def _post(url: str, body: bytes) -> int:
    request = urllib.request.Request(  # noqa: S310 - http URL built from the peer template
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(  # noqa: S310 - http URL built from the peer template
            request, timeout=REQUEST_TIMEOUT_SECONDS
        ) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code
    except (OSError, http.client.HTTPException):
        return 0


def own_address(host: str, port: int) -> str | None:
    """The address this instance reaches *host* from, or ``None`` while *host* has none.

    Args:
        host: name of the peer.
        port: any port of the peer; nothing is sent.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect((host, port))
        except OSError:
            return None
        return probe.getsockname()[0]


def request_seed(
    *,
    host_id: str,
    peers: Sequence[str],
    address: Callable[[str], str],
    port: int,
    secret: bytes,
    post: Callable[[str, bytes], int] = _post,
    clock: Callable[[], float] = time.time,
) -> str | None:
    """Ask the peers for a seed, replicas first, and return the donor's host id.

    Args:
        host_id: this instance's host id.
        peers: every instance's host id.
        address: maps a host id to its elector's address.
        port: the electors' HTTP port.
        secret: the shared seed secret.
        post: HTTP POST, ``(url, body) -> status``.
        clock: epoch seconds.
    """
    for replica_only in (True, False):
        for peer in peers:
            if peer == host_id:
                continue
            target = address(peer)
            receiver = own_address(target, port)
            if receiver is None:
                continue
            stamp = int(clock())
            body: Mapping[str, object] = {
                "host": host_id,
                "address": receiver,
                "stamp": stamp,
                "token": token(secret, host_id, peer, receiver, stamp),
                "replica_only": replica_only,
            }
            url = f"http://{target}:{port}/seed"
            if post(url, json.dumps(body).encode()) == 202:
                return peer
    return None


def without_donor(
    *,
    host_id: str,
    peers: Sequence[str],
    note: Callable[[str], Note],
    founder: bool,
    sealed: bool,
    asked_at: int | None = None,
) -> int:
    """Settle a round in which no peer donated, and return the exit code.

    The word "empty" is a note in the store of the lock, not a call to the peers' HTTP port:
    Swarm resolves a service only to healthy tasks, and on a first install no
    instance is healthy yet, so all of them would wait for each other.

    Args:
        host_id: this instance's host id.
        peers: every instance's host id.
        note: maps a host id to its "I am empty" key.
        founder: whether this instance may create a new database.
        sealed: whether a writer asks for the word of the founder, too, before
            it opens.
        asked_at: revision of the founder's question; ``None`` asks now.

    Returns:
        ``EVERY_PEER_EMPTY_EXIT_CODE`` when the founder may create a new
        database, else ``ASK_AGAIN_EXIT_CODE``. A founder that waits prints the
        revision of its question for the next round.
    """
    try:
        if founder:
            asked, silent = silent_peers(
                [peer for peer in peers if peer != host_id], note, asked_at
            )
            if not silent:
                return EVERY_PEER_EMPTY_EXIT_CODE
            sys.stdout.write(f"{asked}\n")
            sys.stderr.write(
                f"infinito-ha: waiting for {', '.join(silent)}:"
                " no copy and no word that it is empty\n"
            )
        if sealed or not founder:
            note(host_id).publish()
    except LockError as error:
        sys.stderr.write(f"infinito-ha: waiting for {note(host_id).place}: {error}\n")
    return ASK_AGAIN_EXIT_CODE


def is_alone(
    peers: Sequence[str],
    note: Callable[[str], Note],
    wait: Callable[[float], object] = time.sleep,
) -> bool:
    """Whether every other instance says that it is empty.

    Args:
        peers: every other instance's host id.
        note: maps a host id to its "I am empty" key.
        wait: pause between two looks.
    """
    asked_at = None
    for _ in range(ALONE_SECONDS // ALONE_LOOK_SECONDS):
        try:
            asked_at, silent = silent_peers(peers, note, asked_at)
        except LockError as error:
            sys.stderr.write(f"infinito-ha: nobody can be asked: {error}\n")
        else:
            if not silent:
                return True
        wait(ALONE_LOOK_SECONDS)
    return False


def withdraw_note(note: Callable[[str], Note], host_id: str) -> int:
    """Take the word "empty" back, and return the exit code: 1 while it may still stand.

    Args:
        note: maps a host id to its "I am empty" key.
        host_id: this instance's host id.
    """
    try:
        note(host_id).withdraw()
    except LockError as error:
        sys.stderr.write(
            f"infinito-ha: an older note 'empty' may stand for"
            f" {EMPTY_NOTE_SECONDS} seconds: {error}\n"
        )
        return 1
    return 0


def seed_position(binlog_info: str = BINLOG_INFO) -> str:
    """The GTID position the restored copy ends at, from ``mariadb-backup``'s binlog info.

    Args:
        binlog_info: the info file inside the restored data directory.
    """
    fields = Path(binlog_info).read_text(encoding="utf-8").split()
    return fields[2] if len(fields) >= 3 else ""


def main(argv: Sequence[str]) -> int:
    from .config import address_of, build_note, build_role, parse_args
    from .sealed import SealedRole

    args = parse_args([])
    role = build_role(args)

    def note(host: str) -> Note:
        return build_note(args, host)

    words = list(argv)[1:]
    match list(argv):
        case (
            ["request"]
            | ["request", "diverged" | "founder"]
            | ["request", "founder", _]
        ):
            donor = request_seed(
                host_id=args.host_id,
                peers=role.peers,
                address=address_of(args),
                port=args.port,
                secret=Path(args.replication_password_file).read_bytes().strip(),
            )
            if donor is not None:
                sys.stdout.write(f"{donor}\n")
                return 0
            if words == ["diverged"]:
                return ASK_AGAIN_EXIT_CODE
            return without_donor(
                host_id=args.host_id,
                peers=role.peers,
                note=note,
                founder=words[:1] == ["founder"],
                sealed=isinstance(role, SealedRole),
                asked_at=int(words[1]) if len(words) == 2 else None,
            )
        case ["alone"]:
            return 0 if is_alone(role.peers, note) else 1
        case ["withdraw"]:
            return withdraw_note(note, args.host_id)
        case ["attach", donor]:
            role.attach_seed(donor, seed_position())
            return 0
    sys.stderr.write(__doc__ or "")
    return USAGE_EXIT_CODE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
