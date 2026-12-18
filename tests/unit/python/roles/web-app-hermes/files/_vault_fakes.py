from __future__ import annotations

import base64
import contextlib
import importlib.util
import io
import itertools
import json
import shutil
import sys
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from utils.cache.files import PROJECT_ROOT


def _module(name: str, relative: str) -> object:
    spec = importlib.util.spec_from_file_location(name, PROJECT_ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


VAULT = _module("hermes_vault", "roles/web-app-hermes/files/python/vault.py")
STORE = VAULT.store

USER = "agent"
APP_PASSWORD = "app-password-placeholder"
MASTER = "master-password-placeholder"
VALUE_FLAGS = {"-L", "-u", "--url", "--notes", "-a"}
SHAREABLE = "/Uploads"
SHARE_LINK = "https://cloud.example/s/share-token-placeholder"
CLOCK = itertools.count(1)


def read(path: Path) -> str:
    """Args:
        path: a file the test itself wrote into its temporary folder.

    Returns:
        Its current text.
    """
    return path.read_text(  # nocheck: cache-read - temporary file the test rewrites between reads
        encoding="utf-8"
    )


def current_bytes(path: Path) -> bytes:
    """Args:
        path: a file the test itself wrote into its temporary folder.

    Returns:
        Its current bytes.
    """
    return path.read_bytes(  # nocheck: cache-read - temporary file the test rewrites between reads
    )


def _positional(argv: list) -> list:
    words, skip, positional = [], False, False
    for word in argv:
        if positional:
            words.append(word)
        elif skip:
            skip = False
        elif word == "--":
            positional = True
        elif word in VALUE_FLAGS:
            skip = True
        elif not word.startswith("-"):
            words.append(word)
    return words


def _option(argv: list, flag: str, default: str = "") -> str:
    return argv[argv.index(flag) + 1] if flag in argv else default


def _entry_command(
    command: str, rest: list, words: list, entries: dict, stdin: str
) -> tuple[int, str, str] | None:
    entry = words[1]
    exists = entry in entries
    if exists == (command == "add"):
        return 1, "", f"entry {entry} {'exists' if exists else 'not found'}"
    if command == "show":
        if "-a" in rest:
            return 0, entries[entry]["Password"] + "\n", ""
        shown = {**entries[entry], "Password": "PROTECTED"}
        return (
            0,
            "".join(
                f"{key}: {shown[key]}\n"
                for key in ("Title", "UserName", "Password", "URL")
            ),
            "",
        )
    if command == "rm":
        del entries[entry]
        return None
    if command == "attachment-export":
        attachments = entries[entry].get("attachments", {})
        if words[2] not in attachments:
            return 1, "", f"attachment {words[2]} not found"
        Path(words[3]).write_text(attachments[words[2]])
        return 0, "", ""
    if command == "attachment-import":
        entries[entry].setdefault("attachments", {})[words[2]] = read(Path(words[3]))
    else:
        _write_record(entry, rest, entries, stdin)
    entries[entry]["modified"] = next(CLOCK)
    return None


def _write_record(entry: str, rest: list, entries: dict, stdin: str) -> None:
    record = entries.setdefault(
        entry,
        {
            "Title": entry.rsplit("/", 1)[-1],
            "UserName": "",
            "Password": "",
            "URL": "",
        },
    )
    record["UserName"] = _option(rest, "-u", record["UserName"])
    record["URL"] = _option(rest, "--url", record["URL"])
    if "-g" in rest:
        record["Password"] = "g" * int(_option(rest, "-L", "20")) + str(next(CLOCK))
    if "-p" in rest:
        record["Password"] = stdin.split("\n")[1]


def fake_keepass(argv: list, stdin: str) -> tuple[int, str, str]:
    """Args:
        argv: a keepassxc-cli command line.
        stdin: its standard input, the master password first.

    Returns:
        Exit code, standard output and standard error of a keepassxc-cli
        that keeps its database as JSON.
    """
    command, rest = argv[1], argv[2:]
    words = _positional(rest)
    database = Path(words[0])
    if stdin.split("\n", 1)[0] != MASTER:
        return 1, "", "invalid credentials"
    if command == "db-create":
        database.write_text(json.dumps({"entries": {}}))
        return 0, "", ""
    data = json.loads(read(database))
    entries = data["entries"]
    if command == "ls":
        group = words[1] if len(words) > 1 else ""
        return (
            0,
            "".join(f"{name}\n" for name in sorted(entries) if name.startswith(group)),
            "",
        )
    if command == "mkdir":
        return 0, "", ""
    if command == "merge":
        for name, value in json.loads(read(Path(words[1])))["entries"].items():
            if name not in entries or value["modified"] > entries[name]["modified"]:
                entries[name] = value
    else:
        answer = _entry_command(command, rest, words, entries, stdin)
        if answer is not None:
            return answer
    database.write_text(json.dumps(data))
    return 0, "", ""


class Store:
    def __init__(self) -> None:
        self.body: bytes | None = None
        self.version = 0
        self.etags = True
        self.interleave = None
        self.puts = 0
        self.path = "/Credentials/agent.kdbx"
        self.folders: set = set()
        self.mkcols: list = []
        self.mkcol_refusal: int | None = None
        self.shares: list = []
        self.share_refusal: int | None = None
        self.unshares: list = []

    def etag(self) -> str:
        return f'"v{self.version}"'

    def dav_path(self) -> str:
        return f"/{STORE.DAV_ROOT}/{USER}{self.path}"


def _handler(store: Store) -> type:
    expected = "Basic " + base64.b64encode(f"{USER}:{APP_PASSWORD}".encode()).decode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            return

        def _reply(self, status: int, body: bytes = b"", etag: bool = False) -> None:
            self.send_response(status)
            if etag and store.etags:
                self.send_header("ETag", store.etag())
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self) -> bool:
            if self.headers.get("Authorization") == expected:
                return True
            self._reply(401)
            return False

        def do_GET(self) -> None:
            if not self._authorized():
                return
            if self.path != store.dav_path() or store.body is None:
                self._reply(404)
                return
            self._reply(200, store.body, etag=True)

        def do_MKCOL(self) -> None:
            if not self._authorized():
                return
            store.mkcols.append(self.path)
            if store.mkcol_refusal is not None:
                self._reply(store.mkcol_refusal)
            elif self.path in store.folders:
                self._reply(405)
            else:
                store.folders.add(self.path)
                self._reply(201)

        def do_POST(self) -> None:
            if not self._authorized():
                return
            body = self.rfile.read(int(self.headers["Content-Length"])).decode()
            form = dict(urllib.parse.parse_qsl(body))
            store.shares.append(
                {"path": self.path, "api": self.headers.get("OCS-APIRequest"), **form}
            )
            if store.share_refusal is not None:
                self._reply(store.share_refusal)
                return
            data = {"id": len(store.shares), "url": SHARE_LINK}
            self._reply(200, json.dumps({"ocs": {"data": data}}).encode())

        def do_DELETE(self) -> None:
            if not self._authorized():
                return
            store.unshares.append(self.path)
            self._reply(200)

        def do_PUT(self) -> None:
            if not self._authorized():
                return
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if store.interleave is not None:
                interleave, store.interleave = store.interleave, None
                interleave(store)
            if self.headers.get("If-None-Match") == "*" and store.body is not None:
                self._reply(412)
                return
            match = self.headers.get("If-Match")
            if store.etags and match is not None and match != store.etag():
                self._reply(412)
                return
            store.body, store.version, store.puts = (
                body,
                store.version + 1,
                store.puts + 1,
            )
            self._reply(204)

    return Handler


class VaultCase:
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.store = Store()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(self.store))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.bootstrap = self.tmp / "bootstrap.json"
        self.write_bootstrap(APP_PASSWORD, MASTER)
        self.log = self.tmp / "logs" / "vault.log"

    def write_bootstrap(self, app_password: str, master: str) -> None:
        self.bootstrap.write_text(
            json.dumps(
                {
                    "vault_nextcloud_app_password": app_password,
                    "vault_master_password": master,
                }
            )
        )

    def env(self, exports: dict | None = None, importable: list | None = None) -> dict:
        return {
            "HERMES_VAULT_IMPORTABLE_ENV": json.dumps(importable or []),
            "HERMES_VAULT_SHAREABLE_PATHS": json.dumps([SHAREABLE]),
            "HERMES_VAULT_URL": f"http://127.0.0.1:{self.server.server_address[1]}/",
            "HERMES_VAULT_USER": USER,
            "HERMES_VAULT_PATH": self.store.path,
            "HERMES_VAULT_BOOTSTRAP": str(self.bootstrap),
            "HERMES_VAULT_LOG": str(self.log),
            "HERMES_VAULT_EXPORTS": json.dumps(exports or {}),
        }

    def vault(
        self,
        exports: dict | None = None,
        importable: list | None = None,
        runner: object = fake_keepass,  # nocheck: clean.default-value -- fixture
    ) -> object:
        return STORE.Vault(STORE.Settings(self.env(exports, importable)), runner)

    def stored(self) -> dict:
        return json.loads(self.store.body)["entries"]

    def log_lines(self) -> list:
        return [json.loads(line) for line in read(self.log).splitlines()]

    def main(self, *argv: str, exports: dict | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = VAULT.main(list(argv), self.env(exports), fake_keepass)
        return code, out.getvalue(), err.getvalue()
