"""Run the real MariaDB HA entry point several times on one machine, beside an etcd stand-in."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT, read_text

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

ENTRYPOINT = PROJECT_ROOT / "roles/svc-db-mariadb/files/shell/ha_entrypoint.sh"
RELAY = PROJECT_ROOT / "roles/svc-db-mariadb/files/python/seed_relay.py"
ELECTOR = PROJECT_ROOT / "roles/sys-svc-engine/files/python/infinito_elector"
DATADIR = "/var/lib/mysql"
SECRET = "stand-in"


class QuietHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        self.answer()

    def answer(self) -> None:
        raise NotImplementedError

    def body(self) -> bytes:
        return self.rfile.read(int(self.headers["Content-Length"]))

    def reply(self, status: int, payload: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args: object) -> None:
        return


class Etcd:
    """The etcd v3 JSON gateway in memory, with revisions and leases that run out.

    Attributes:
        refused: the paths it answers with a server error.
    """

    def __init__(self) -> None:
        self.refused: set[str] = set()
        self._revision = 1
        self._skipped = 0.0
        self._keys: dict[str, dict[str, str]] = {}
        self._leases: dict[str, tuple[int, float]] = {}
        self._next_lease = 0
        self._lock = threading.Lock()

    def skip(self, seconds: float) -> None:
        with self._lock:
            self._skipped += seconds

    def keys(self) -> set[str]:
        with self._lock:
            self._expire()
            return set(self._keys)

    def call(self, path: str, body: dict) -> tuple[int, dict]:
        with self._lock:
            if path in self.refused:
                return 503, {}
            self._expire()
            reply = getattr(self, "_" + path.removeprefix("/v3/").replace("/", "_"))(
                body
            )
            return 200, {"header": {"revision": str(self._revision)}, **reply}

    def handler(self) -> type[QuietHandler]:
        etcd = self

        class Handler(QuietHandler):
            def answer(self) -> None:
                status, reply = etcd.call(self.path, json.loads(self.body()))
                self.reply(status, json.dumps(reply).encode())

        return Handler

    def _now(self) -> float:
        return time.monotonic() + self._skipped

    def _expire(self) -> None:
        for lease in [i for i, (_, end) in self._leases.items() if end <= self._now()]:
            self._lease_revoke({"ID": lease})

    def _auth_authenticate(self, _body: dict) -> dict:
        return {"token": "stand-in"}

    def _lease_grant(self, body: dict) -> dict:
        self._next_lease += 1
        ttl = int(body["TTL"])
        self._leases[str(self._next_lease)] = (ttl, self._now() + ttl)
        return {"ID": str(self._next_lease), "TTL": str(ttl)}

    def _lease_keepalive(self, body: dict) -> dict:
        lease = str(body["ID"])
        if lease not in self._leases:
            return {"result": {"ID": lease}}
        ttl = self._leases[lease][0]
        self._leases[lease] = (ttl, self._now() + ttl)
        return {"result": {"ID": lease, "TTL": str(ttl)}}

    def _lease_revoke(self, body: dict) -> dict:
        lease = str(body["ID"])
        self._leases.pop(lease, None)
        held = [key for key, entry in self._keys.items() if entry["lease"] == lease]
        for key in held:
            self._kv_deleterange({"key": key})
        return {}

    def _kv_put(self, body: dict) -> dict:
        self._revision += 1
        self._keys[body["key"]] = {
            "key": body["key"],
            "value": body["value"],
            "lease": str(body["lease"]),
            "mod_revision": str(self._revision),
        }
        return {}

    def _kv_deleterange(self, body: dict) -> dict:
        if self._keys.pop(body["key"], None):
            self._revision += 1
        return {}

    def _kv_range(self, body: dict) -> dict:
        entry = self._keys.get(body["key"])
        return {"kvs": [entry]} if entry else {}

    def _kv_txn(self, body: dict) -> dict:
        if body["compare"][0]["key"] in self._keys:
            return {}
        self._kv_put(body["success"][0]["request_put"])
        return {"succeeded": True}


def serve(address: str, port: int, handler: type[QuietHandler]) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((address, port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def address(host: str) -> str:
    return f"127.0.0.{host}"


class Instance:
    """One running entry point with its own data directory, address and stand-ins.

    Args:
        root: directory of all instances; this one lives below its host id.
        host: host id, also the last number of its address.
        env: environment beyond what every instance needs.
        stubs: name on the path -> stand-in file.
    """

    def __init__(
        self, root: Path, host: str, env: Mapping[str, str], stubs: Mapping[str, Path]
    ) -> None:
        self.host = host
        self.root = root / host
        self.datadir = self.root / "datadir"
        self.datadir.mkdir(parents=True, exist_ok=True)
        self.calls = self.root / "calls.log"
        self.stderr = self.root / "stderr.log"
        self.process: subprocess.Popen | None = None
        self._bin = self.root / "bin"
        self._bin.mkdir()
        for name, stub in stubs.items():
            shutil.copy(stub, self._bin / name)
            (self._bin / name).chmod(0o755)
        self._script = self._copy(ENTRYPOINT, "entrypoint")
        relay = self._copy(RELAY, "relay")
        for source in sorted(ELECTOR.glob("*.py")):
            self._copy(source, "python/infinito_elector")
        secret = self.root / "secret"
        secret.write_text(SECRET)
        self._env = {
            **os.environ,
            "PATH": f"{self._bin}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": str(self.root / "python"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "REAL_PYTHON": sys.executable,
            "REAL_SLEEP": shutil.which("sleep"),
            "STUB_LOG": str(self.calls),
            "STUB_DATADIR": str(self.datadir),
            "STUB_INSTANCES": str(root),
            "ELECTOR_ENGINE": "mariadb",
            "ELECTOR_HOST_ID": host,
            "ELECTOR_PEER_TEMPLATE": "127.0.0.{host}",
            "ELECTOR_ETCD_USER": "stand-in",
            "ELECTOR_ETCD_PASSWORD_FILE": str(secret),
            "ELECTOR_KEY": "/infinito/mariadb/writer",
            "ELECTOR_SEED_RELAY": str(relay),
            "ELECTOR_MARIADB_DEFAULTS_FILE": str(secret),
            "ELECTOR_MARIADB_SOCKET": str(self.root / "mysqld.sock"),
            "ELECTOR_MARIADB_LOCAL_USER": "mysql",
            "ELECTOR_REPLICATION_USER": "replication",
            "ELECTOR_REPLICATION_PASSWORD_FILE": str(secret),
            **env,
        }

    def _copy(self, source: Path, folder: str) -> Path:
        target = self.root / folder / source.name
        target.parent.mkdir(parents=True, exist_ok=True)
        text = read_text(str(source)).replace(DATADIR, str(self.datadir))
        backup = f'BACKUP_DIR = "{self.root / "backup"}"'
        text = re.sub(r'^BACKUP_DIR = "[^"]+"', backup, text, flags=re.MULTILINE)
        own = address(self.host) if source.parent == ELECTOR else "127.0.0.1"
        text = text.replace("0.0.0.0", own)  # noqa: S104 - narrows the bind to the loopback interface
        target.write_text(text)
        return target

    def start(self) -> Instance:
        with self.stderr.open("a") as stderr, self.calls.open("a"):
            self.process = subprocess.Popen(
                ["bash", str(self._script), "mariadbd"],
                env=self._env,
                stdout=subprocess.DEVNULL,
                stderr=stderr,
                start_new_session=True,
            )
        return self

    def seed(self, *words: str) -> int:
        """The exit code of the seed module, run beside the entry point."""
        module = [sys.executable, "-m", "infinito_elector.mariadb_seed", *words]
        return subprocess.run(
            module, env=self._env, capture_output=True, check=False
        ).returncode

    def stop(self) -> None:
        if self.process is None:
            return
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self.process.pid, signal.SIGKILL)
        self.process.wait()

    def log(self) -> str:
        return self.stderr.read_text()  # nocheck: cache-read tempdir

    def commands(self) -> list[str]:
        return self.calls.read_text().splitlines()  # nocheck: cache-read tempdir

    def called(self, line: str) -> bool:
        return line in self.commands()

    def holds(self, name: str) -> bool:
        return (self.datadir / name).exists()
