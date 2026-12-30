"""The Lua files of the crawler protection behind a stand-in for nginx."""

from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, NamedTuple, Self

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.services.crawlers import (
    PROXY_APPLICATION_ID,
    SHARED_APPLICATION_ID,
    get_crawlers_config,
)
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles" / SHARED_APPLICATION_ID
FIXTURE = Path(__file__).parent / "fixtures" / "proxy.lua"
TEXTS = {
    "en": {
        **load_yaml_any(ROLE / "files" / "crawlers_i18n.yml"),
        "dir": "ltr",
    },
    "ar": {
        **dict.fromkeys(load_yaml_any(ROLE / "files" / "crawlers_i18n.yml"), "نص"),
        "dir": "rtl",
    },
}


class Question(NamedTuple):
    path: str
    cookie: str
    authorization: str


class Answer(NamedTuple):
    outcome: str
    detail: str
    way: str
    status: str
    retry_after: str
    asked: str


def services_of(application_id: str) -> dict[str, Any]:
    """
    Args:
        application_id: the role to read.

    Returns:
        Its unrendered ``meta/services.yml``.
    """
    return load_yaml_any(
        PROJECT_ROOT / "roles" / application_id / ROLE_FILE_META_SERVICES
    )


def rules_of(application_id: str, crawlers: dict[str, Any]) -> dict[str, Any]:
    """
    Args:
        application_id: the application to protect.
        crawlers: its ``crawlers`` block.

    Returns:
        The rules the front proxy would get for it.
    """
    return get_crawlers_config(
        {
            application_id: {
                "services": {entity_name(application_id): {"crawlers": crawlers}}
            },
            SHARED_APPLICATION_ID: {"services": services_of(SHARED_APPLICATION_ID)},
            PROXY_APPLICATION_ID: {"services": services_of(PROXY_APPLICATION_ID)},
        },
        application_id,
    )


def _lua(value: Any) -> str:
    if isinstance(value, dict):
        pairs = (f"[{_lua(key)}]={_lua(item)}" for key, item in value.items())
        return "{" + ",".join(pairs) + "}"
    if isinstance(value, (list, tuple)):
        return "{" + ",".join(map(_lua, value)) + "}"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return '"' + "".join(f"\\{byte:03d}" for byte in str(value).encode()) + '"'


class Proxy:
    """One nginx worker with an empty memory and an application behind it.

    Args:
        rules: what ``lookup('crawlers', application_id)`` returns.
        sessions: the cookies the application counts as signed in.
        tokens: ``Authorization`` values and the status the application
            answers its question with; 401 for any other value.
    """

    def __init__(
        self,
        rules: dict[str, Any],
        sessions: tuple[str, ...] = (),
        tokens: dict[str, int] | None = None,
    ) -> None:
        self.rules = rules
        self.sessions = set(sessions)
        self.tokens = tokens or {}
        self.broken = False
        self.questions: list[Question] = []
        self.logged: list[str] = []

    def __enter__(self) -> Self:
        self._folder = tempfile.TemporaryDirectory()
        folder = Path(self._folder.name)
        (folder / "rules").write_text(f"return {_lua(self.rules)}", encoding="utf-8")
        (folder / "texts.json").write_text(f"return {_lua(TEXTS)}", encoding="utf-8")
        for page in ("busy.html", "notice.html"):
            (folder / page).write_text(
                '<p lang="[[lang]]" dir="[[dir]]">[[busy_notice]]</p>'
                '<a href="[[sign_in_address]]">[[sign_in]]</a>',
                encoding="utf-8",
            )
        self._worker = subprocess.Popen(
            [
                "luajit",
                str(FIXTURE),
                str(ROLE / "files" / "lua"),
                str(folder / "rules"),
                f"{folder}/",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        return self

    def __exit__(self, *_error: object) -> None:
        self._worker.stdin.close()
        self._worker.wait(10)
        self._worker.stdout.close()
        self._folder.cleanup()

    def _status(self, question: Question) -> int:
        self.questions.append(question)
        if self.broken:
            return 502
        if question.authorization:
            return self.tokens.get(question.authorization, 401)
        return 200 if question.cookie in self.sessions else 303

    def visit(self, uri: str, at: float = 0, **request: str | None) -> Answer:
        """
        Args:
            uri: the address as the visitor sends it, with its query.
            at: seconds on the clock of the proxy.
            request: ``path`` (the decoded path), ``method``, ``cookie``,
                ``authorization``, ``address`` (IPv4, or IPv6 with every
                zero written), ``agent``, ``host`` (``None`` sends none),
                ``language``, ``identity`` (a forged identity header) and
                ``check`` (the status of the check page, or ``down``).

        Returns:
            Where the visit ends: ``app``, ``busy`` or ``redirect``.
        """
        fields = {
            "path": uri.partition("?")[0],
            "method": "GET",
            "address": "203.0.113.7",
            "agent": "Browser",
            "host": "app.example",
            "check": "401",
            **request,
            "uri": uri,
            "at": str(at),
        }
        self._send(
            " ".join(
                f"{name}={value.encode().hex()}"
                for name, value in fields.items()
                if value is not None
            )
        )
        for line in self._worker.stdout:
            kind, *parts = line.split()
            words = [bytes.fromhex(part[1:]).decode() for part in parts]
            if kind == "done":
                return Answer(*words)
            if kind == "log":
                self.logged.extend(words)
            else:
                self._send(self._reply(kind, words))
        raise AssertionError(f"luajit ended with {self._worker.wait(10)} and no answer")

    def kept(self, at: float) -> list[bytes]:
        """
        Args:
            at: seconds on the clock of the proxy.

        Returns:
            The names of all entries its memory still holds then.
        """
        self._send(f"at={str(at).encode().hex()}")
        _, *names = self._worker.stdout.readline().split()
        return [bytes.fromhex(name[1:]) for name in names]

    def _reply(self, kind: str, words: list[str]) -> str:
        if kind == "find":
            pattern, subject = words
            if pattern.endswith("$"):
                pattern = pattern[:-1] + r"\Z"
            return str(bool(re.search(pattern, subject))).lower()
        if kind == "app":
            return str(self._status(Question(*words)))
        raise AssertionError(kind)

    def _send(self, line: str) -> None:
        self._worker.stdin.write(line + "\n")
        self._worker.stdin.flush()
