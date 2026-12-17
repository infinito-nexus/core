from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import time
import urllib.parse
from collections.abc import Callable
from pathlib import Path

WEBDAV_FILE = "webdav.py"
BOOTSTRAP_KEYS = ("vault_nextcloud_app_password", "vault_master_password")
ATTEMPTS = 5
PASSWORD_LENGTH = 32
PASSWORD_LENGTH_MIN = 16
PASSWORD_LENGTH_MAX = 128
HIDDEN_ATTRIBUTES = ("Password",)
DAV_ROOT = "remote.php/dav/files"
MISSING = "the database does not exist; the deploy creates it with 'init'"
SETTINGS = {
    "url": "HERMES_VAULT_URL",
    "user": "HERMES_VAULT_USER",
    "path": "HERMES_VAULT_PATH",
    "bootstrap": "HERMES_VAULT_BOOTSTRAP",
}

Runner = Callable[[list, str], "tuple[int, str, str]"]


def _load_webdav() -> object:
    spec = importlib.util.spec_from_file_location(
        "infinito_webdav", Path(__file__).with_name(WEBDAV_FILE)
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


webdav = _load_webdav()
VaultError = webdav.VaultError
WebDav = webdav.WebDav


def subprocess_runner(argv: list, stdin: str) -> tuple[int, str, str]:
    """Args:
        argv: the command line.
        stdin: its standard input.

    Returns:
        Exit code, standard output and standard error.
    """
    result = subprocess.run(
        argv, input=stdin, capture_output=True, text=True, check=False
    )
    return result.returncode, result.stdout, result.stderr


def load_bootstrap(path: str) -> dict:
    """Args:
        path: the 0600 bootstrap file the deploy writes.

    Returns:
        The Nextcloud app password and the master password, by their keys.

    Raises:
        VaultError: the file is unreadable or one of the two values is empty.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise VaultError(
            f"the bootstrap file {path} is missing or unreadable"
        ) from None
    if not isinstance(data, dict):
        raise VaultError(f"the bootstrap file {path} holds no mapping")
    missing = [key for key in BOOTSTRAP_KEYS if not data.get(key)]
    if missing:
        raise VaultError(f"the bootstrap file {path} lacks {', '.join(missing)}")
    return {key: str(data[key]) for key in BOOTSTRAP_KEYS}


def _importable(raw: str | None) -> list:
    try:
        names = json.loads(raw or "[]")
    except ValueError:
        names = None
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise VaultError("HERMES_VAULT_IMPORTABLE_ENV is no JSON list of names")
    return names


class Settings:
    def __init__(self, env: dict) -> None:
        """Args:
            env: the process environment the deploy rendered.

        Raises:
            VaultError: a required setting is unset, the exports are no
                JSON mapping or the importable names are no JSON list.
        """
        missing = [name for name in SETTINGS.values() if not env.get(name)]
        if missing:
            raise VaultError(f"unset: {', '.join(missing)}")
        self.url, self.user, self.path, self.bootstrap = (
            env[name] for name in SETTINGS.values()
        )
        self.log = env.get("HERMES_VAULT_LOG", "")
        self.importable = _importable(env.get("HERMES_VAULT_IMPORTABLE_ENV"))
        try:
            self.exports = json.loads(env.get("HERMES_VAULT_EXPORTS") or "{}")
        except ValueError:
            self.exports = None
        if not isinstance(self.exports, dict):
            raise VaultError("HERMES_VAULT_EXPORTS is no JSON mapping")

    def _dav_url(self, parts: list) -> str:
        user = urllib.parse.quote(self.user)
        path = "".join("/" + urllib.parse.quote(part) for part in parts)
        return f"{self.url.rstrip('/')}/{DAV_ROOT}/{user}{path}"

    def _parts(self) -> list:
        return [part for part in self.path.split("/") if part]

    def file_url(self) -> str:
        """Returns:
        The WebDAV URL of the database in the user's Nextcloud files.
        """
        return self._dav_url(self._parts())

    def folder_urls(self) -> list:
        """Returns:
        The WebDAV URL of every folder above the database, outermost first.
        """
        parts = self._parts()[:-1]
        return [
            self._dav_url(parts[:depth]) + "/" for depth in range(1, len(parts) + 1)
        ]


class KeePass:
    def __init__(self, master: str, runner: Runner = subprocess_runner) -> None:
        self._master = master
        self._runner = runner

    def run(
        self,
        *args: str,
        check: bool = True,  # nocheck: clean.default-value -- only -p prompts
        repeat: bool = False,
        secrets: tuple = (),
    ) -> str:
        """Args:
            args: the keepassxc-cli command and its arguments.
            check: raise on a failed command.
            repeat: send the master password twice, as db-create asks.
            secrets: one line each on stdin after the master password, for the
                prompts of ``-p``; never part of the command line.

        Returns:
            The command's standard output.

        Raises:
            VaultError: the command failed while ``check`` is set; the error
                names the command only, never an input.
        """
        stdin = f"{self._master}\n" * (2 if repeat else 1)
        stdin += "".join(f"{secret}\n" for secret in secrets)
        code, out, _ = self._runner(["keepassxc-cli", *args], stdin)
        if code != 0 and check:
            raise VaultError(f"keepassxc-cli {args[0]} failed with exit code {code}")
        return out


def _audit(log: str, action: str, entry: str, outcome: str) -> None:
    if not log:
        return
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    Path(log).parent.mkdir(parents=True, exist_ok=True)
    with Path(log).open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {"time": stamp, "action": action, "entry": entry, "outcome": outcome}
            )
            + "\n"
        )


def _fields(text: str) -> dict:
    fields = {}
    for line in text.splitlines():
        name, separator, value = line.partition(": ")
        if separator and name not in HIDDEN_ATTRIBUTES:
            fields[name] = value
    return fields


def _changes(username: str, url: str, notes: str) -> list:
    return (
        (["-u", username] if username else [])
        + (["--url", url] if url else [])
        + (["--notes", notes] if notes else [])
    )


class Vault:
    def __init__(self, settings: Settings, runner: Runner = subprocess_runner) -> None:
        secrets = load_bootstrap(settings.bootstrap)
        self.settings = settings
        self.dav = WebDav(
            settings.file_url(),
            settings.folder_urls(),
            settings.user,
            secrets["vault_nextcloud_app_password"],
        )
        self.keepass = KeePass(secrets["vault_master_password"], runner)

    def _fetch(self) -> tuple[bytes, str]:
        body, etag = self.dav.get()
        if body is None:
            raise VaultError(MISSING)
        if not etag:
            raise VaultError(
                "the server sent no ETag, so If-Match cannot guard a write against a concurrent edit; refusing to write"
            )
        return body, etag

    def _read(self, *args: str) -> str:
        body, _ = self.dav.get()
        if body is None:
            raise VaultError(MISSING)
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp, "vault.kdbx")
            database.write_bytes(body)
            return self.keepass.run(
                args[0], "-q", *args[1:-1], "--", str(database), args[-1]
            )

    def _write(self, action: str, entry: str, operation: Callable[[str], None]) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ours, theirs = Path(tmp, "ours.kdbx"), Path(tmp, "theirs.kdbx")
            body, etag = self._fetch()
            ours.write_bytes(body)
            operation(str(ours))
            for attempt in range(ATTEMPTS):
                if self.dav.put(ours.read_bytes(), etag):
                    _audit(
                        self.settings.log,
                        action,
                        entry,
                        "merged" if attempt else "stored",
                    )
                    return
                body, etag = self._fetch()
                theirs.write_bytes(body)
                self.keepass.run("merge", "-q", "-s", str(theirs), str(ours))
                theirs.replace(ours)
        _audit(self.settings.log, action, entry, "conflict")
        raise VaultError(f"gave up after {ATTEMPTS} conflicting writes")

    def _groups(self, database: str, entry: str) -> None:
        parts = entry.split("/")[:-1]
        for depth in range(1, len(parts) + 1):
            self.keepass.run(
                "mkdir", "-q", "--", database, "/".join(parts[:depth]), check=False
            )

    def init(self) -> str:
        """Returns:
        ``created`` when the database was new, ``exists`` when one was
        already there and stays untouched.
        """
        if self.dav.get()[0] is not None:
            return "exists"
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp, "vault.kdbx")
            self.keepass.run("db-create", "-p", str(database), repeat=True)
            outcome = "created" if self.dav.create(database.read_bytes()) else "exists"
        _audit(self.settings.log, "init", self.settings.path, outcome)
        return outcome

    def list(self, group: str = "") -> list:
        """Args:
            group: the group to list; empty for the whole database.

        Returns:
            Every entry path below ``group``.
        """
        body, _ = self.dav.get()
        if body is None:
            raise VaultError(MISSING)
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp, "vault.kdbx")
            database.write_bytes(body)
            listing = self.keepass.run(
                "ls", "-q", "-R", "-f", "--", str(database), *([group] if group else [])
            )
        return [line for line in listing.splitlines() if line.strip()]

    def show(self, entry: str) -> dict:
        """Args:
            entry: the entry path.

        Returns:
            The entry's attributes without its password.
        """
        return _fields(self._read("show", entry))

    def secret(self, entry: str) -> str:
        """Args:
            entry: the entry path.

        Returns:
            The entry's password, for a start-up export only.

        Raises:
            VaultError: the password spans lines and cannot be exported.
        """
        value = self._read("show", "-s", "-a", "Password", entry).rstrip("\n")
        if "\n" in value:
            raise VaultError(f"the password of {entry} spans lines")
        return value

    def add(
        self,
        entry: str,
        username: str = "",
        url: str = "",
        notes: str = "",
        length: int = PASSWORD_LENGTH,
    ) -> None:
        """Args:
        entry: the new entry path.
        username: its user name.
        url: its URL.
        notes: its notes.
        length: the length of the generated password.
        """

        def operation(database: str) -> None:
            self._groups(database, entry)
            self.keepass.run(
                "add",
                "-q",
                "-g",
                "-L",
                str(length),
                *_changes(username, url, notes),
                "--",
                database,
                entry,
            )

        self._write("add", entry, operation)

    def edit(
        self,
        entry: str,
        username: str = "",
        url: str = "",
        notes: str = "",
        generate: bool = False,
        length: int = PASSWORD_LENGTH,
    ) -> None:
        """Args:
        entry: the entry path.
        username: a new user name, empty to keep it.
        url: a new URL, empty to keep it.
        notes: new notes, empty to keep them.
        generate: replace the password by a generated one.
        length: the length of a generated password.
        """
        generated = ["-g", "-L", str(length)] if generate else []
        self._write(
            "edit",
            entry,
            lambda database: self.keepass.run(
                "edit",
                "-q",
                *generated,
                *_changes(username, url, notes),
                "--",
                database,
                entry,
            ),
        )

    def delete(self, entry: str, confirmed: bool = False) -> str:
        """Args:
            entry: the entry path.
            confirmed: the operator confirmed this deletion.

        Returns:
            ``deleted``, or ``confirmation required`` without a confirmation.
        """
        if not confirmed:
            _audit(self.settings.log, "delete", entry, "confirmation required")
            return "confirmation required"
        _audit(self.settings.log, "delete", entry, "confirmed")
        self._write(
            "delete",
            entry,
            lambda database: self.keepass.run("rm", "-q", "--", database, entry),
        )
        return "deleted"

    def _attachment(self, entry: str, name: str) -> bytes | None:
        body, _ = self.dav.get()
        if body is None:
            raise VaultError(MISSING)
        with tempfile.TemporaryDirectory() as tmp:
            database, exported = Path(tmp, "vault.kdbx"), Path(tmp, "attachment")
            database.write_bytes(body)
            self.keepass.run(
                "attachment-export",
                "-q",
                "--",
                str(database),
                entry,
                name,
                str(exported),
                check=False,
            )
            return exported.read_bytes() if exported.is_file() else None

    def import_file(self, entry: str, name: str, source: str) -> str:
        """Args:
            entry: the entry the file is attached to; created when missing.
            name: the attachment name.
            source: the file to attach.

        Returns:
            ``stored`` after an upload, ``unchanged`` when the entry already
            holds the same file and the database stays untouched.

        Raises:
            VaultError: the source file is unreadable.
        """
        try:
            content = Path(source).read_bytes()
        except OSError:
            raise VaultError(f"the file {source} is missing or unreadable") from None
        if self._attachment(entry, name) == content:
            return "unchanged"

        def operation(database: str) -> None:
            if self.keepass.run("show", "-q", "--", database, entry, check=False) == "":
                self._groups(database, entry)
                self.keepass.run("add", "-q", "--", database, entry)
            self.keepass.run(
                "attachment-import", "-q", "-f", "--", database, entry, name, source
            )

        self._write("import-file", entry, operation)
        return "stored"

    def import_env(self, entry: str, variable: str, env: dict) -> None:
        """Args:
            entry: the entry whose password is set; created when missing.
            variable: the environment variable holding the password; it must be
                on the importable list.
            env: the environment to read the variable from.

        Raises:
            VaultError: the variable is not importable, unset, empty or spans
                lines; the error names the variable only, never its value.
        """
        if variable not in self.settings.importable:
            raise VaultError(f"{variable} is not an importable variable")
        value = env.get(variable) or ""
        if not value:
            raise VaultError(f"{variable} is unset or empty")
        if "\n" in value:
            raise VaultError(f"{variable} spans lines")

        def operation(database: str) -> None:
            if self.keepass.run("show", "-q", "--", database, entry, check=False) == "":
                self._groups(database, entry)
                command = "add"
            else:
                command = "edit"
            self.keepass.run(
                command, "-q", "-p", "--", database, entry, secrets=(value,)
            )

        self._write("import-env", entry, operation)

    def exports(self) -> list:
        """Returns:
        One ``NAME=value`` line per configured export.
        """
        return [
            f"{name}={self.secret(entry)}"
            for name, entry in sorted(self.settings.exports.items())
        ]
