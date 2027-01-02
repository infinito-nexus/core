"""Redact the lines of every application before the Wazuh agent sends them.

Usage::

    relay.py SETTINGS_JSON

Standard input is the datagram socket the log collector of the agent writes to.
"""

from __future__ import annotations

import json
import re
import select
import signal
import socket
import sys
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address, ip_network
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING, Any

import redact

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

DATAGRAM_BYTES = 65536
PAYLOAD_BYTES = 60000
LONGEST_FACT = 1024
QUEUE_PREFIX = b"1:journald:"
EVENTS = "events"
FULL = "full"
RECEIVED, SENT, WITHHELD, FAILED = COUNTED = ("received", "sent", "withheld", "failed")
NONE = "-"
SIGN_IN = "sign-in"
FAILURE, SUCCESS = "failure", "success"
IPV6_NETWORK = 64
REPORTED = ("event", "instance", "image", "vulnerability")

_LINE = re.compile(
    r"(?P<time>[A-Z][a-z]{2} \d\d \d\d:\d\d:\d\d) \S+ "
    r"(?P<tag>[\w.@-]+)(?:\[\d+\])?: (?P<text>.*)",
    re.DOTALL,
)
_REQUEST = re.compile(
    r"(?:(?P<address>[\da-fA-F.:]+) - -|\S+ - (?P<visitor>[\da-fA-F.:]+)) \[[^\]]+\] ",
    re.ASCII,
)
_ACCESS = re.compile(
    _REQUEST.pattern + r'"[^"]*" \d{3} \d+ (?:"[^"]*" )+'
    r'"(?P<application>[\w.-]+)" "(?P<attack>[\w-]+)" "(?P<onion>[\w-]+)"\s*',
    re.ASCII,
)


@dataclass(frozen=True)
class Line:
    """
    Args:
        application: the application the line is about.
        source: the tag the line stands under in the journal.
        text: the message of the line.
        time: when the line was written, in UTC.
        facts: what the line says in words the rules of every application share:
            ``event``, ``outcome``, ``address``, its ``network``, ``instance``,
            ``image`` and ``vulnerability``.
        known: whether an application with the profile ``events`` may send it.
        cut: whether its end is missing, which names the application.
    """

    application: str
    source: str
    text: str
    time: str
    facts: Mapping[str, str] = field(default_factory=dict)
    known: bool = False
    cut: bool = False


def place_of(address: str) -> dict[str, str]:
    """
    Args:
        address: an IP address as a line holds it.

    Returns:
        ``address`` in its short form and the ``network`` one visitor can take
        addresses from: the address itself for IPv4, its /64 for IPv6. Empty
        when it is no address.
    """
    try:
        found = ip_address(address)
    except ValueError:
        return {}
    found = getattr(found, "ipv4_mapped", None) or found
    network = found
    if found.version == 6:
        network = ip_network((found, IPV6_NETWORK), strict=False)
    return {"address": str(found), "network": str(network)}


def written_at(text: str, now: datetime) -> str:
    """
    Args:
        text: month, day and time as the agent writes them, without a year.
        now: the current time in UTC.

    Returns:
        The time in ISO 8601, in the last year that does not put it ahead of now.
    """
    ahead = now + timedelta(days=1)
    for year in (ahead.year, ahead.year - 1):
        try:
            found = datetime.strptime(f"{year} {text} +0000", "%Y %b %d %H:%M:%S %z")
        except ValueError:
            continue
        if found <= ahead:
            return found.strftime("%Y-%m-%dT%H:%M:%SZ")
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


def read_line(datagram: bytes, now: datetime) -> Line | None:
    """
    Args:
        datagram: one journal entry as the log collector of the agent writes it.
        now: the current time in UTC.

    Returns:
        The line, ``None`` when it is none of an application.
    """
    found = _LINE.match(datagram.decode("utf-8", "replace"))
    if found is None:
        return None
    tag = found["tag"][:LONGEST_FACT]
    return Line(
        application=tag,
        source=tag,
        text=found["text"],
        time=written_at(found["time"], now),
    )


def served(line: Line, attacks: Collection[str]) -> Line | None:
    """
    Args:
        line: a line of the front proxy.
        attacks: the classes the front proxy knows for a suspicious request.

    Returns:
        The line of a request with the application it was for, ``None`` for any
        other line. A visitor of the onion service has no address.
    """
    found = _ACCESS.fullmatch(line.text)
    if found is None:
        return replace(line, cut=True) if _REQUEST.match(line.text) else None
    facts = {}
    if found["onion"] == NONE:
        facts = place_of(found["address"] or found["visitor"])
    attack = found["attack"] in attacks
    if attack:
        facts["event"] = found["attack"]
    if found["application"] == NONE:
        return replace(line, facts=facts)
    return replace(line, application=found["application"], facts=facts, known=attack)


@dataclass(frozen=True)
class Form:
    """
    Args:
        pattern: how a line starts. Its groups name what the line says:
            ``failed`` or ``ok`` for a sign-in, the ``address`` of the visitor
            and the ``host`` of the application the sign-in was for.
        application: the only application whose lines may have the form, empty
            for every one.
    """

    pattern: re.Pattern[str]
    application: str = ""

    def read(self, line: Line, hosts: Mapping[str, str]) -> Line | None:
        """
        Args:
            line: a line of an application.
            hosts: the application of each host name.

        Returns:
            The line with what its beginning says, ``None`` when it has another
            form.
        """
        if self.application not in ("", line.application):
            return None
        found = self.pattern.match(line.text.partition("\n")[0])
        if found is None:
            return None
        said = {name: text for name, text in found.groupdict().items() if text}
        facts = place_of(said.get("address", ""))
        if "failed" in said or "ok" in said:
            outcome = FAILURE if "failed" in said else SUCCESS
            facts |= {"event": SIGN_IN, "outcome": outcome}
        named = hosts.get(said.get("host", ""), line.application)
        return replace(line, application=named, facts=facts)


def forms_of(entries: Iterable[Mapping[str, str]]) -> list[Form]:
    return [
        Form(re.compile(entry["pattern"]), entry.get("application", ""))
        for entry in entries
    ]


class Filter:
    """
    Args:
        settings: ``rules`` and ``replacement`` as ``redact.load_rules`` takes
            them, ``proxy``, the tag of the front proxy, and the ``attacks`` it
            tells apart, the tag of the ``reporter`` of this host,
            ``profiles`` per application, the ``profile`` of every other one,
            the ``forms`` a line may have that leaves an application whose
            profile is ``events``, the ``views`` that only read a line which
            leaves anyway, the application of each host name (``hosts``) and
            the ``watcher``, whose own lines would come back to it for ever.

    Raises:
        ValueError: a profile is neither ``full`` nor ``events``.
    """

    def __init__(self, settings: Mapping[str, Any]) -> None:
        self.replacement, self.rules = redact.load_rules(settings)
        self.proxy = settings["proxy"]
        self.attacks = frozenset(settings["attacks"])
        self.reporter = settings["reporter"]
        self.watcher = settings["watcher"]
        self.profiles = settings["profiles"]
        self.default = settings["profile"]
        self.forms = forms_of(settings["forms"])
        self.views = forms_of(settings["views"])
        self.hosts = settings["hosts"]
        for profile in (self.default, *self.profiles.values()):
            if profile not in (FULL, EVENTS):
                raise ValueError(f"a profile is {FULL} or {EVENTS}, not {profile!r}")

    def read(self, datagram: bytes, now: datetime) -> Line | None:
        """
        Args:
            datagram: one journal entry as the log collector of the agent writes it.
            now: the current time in UTC.

        Returns:
            The line and what it says, ``None`` when it is none of an application.
        """
        line = read_line(datagram, now)
        if line is None:
            return None
        if line.source == self.reporter:
            return self._reported(line)
        request = served(line, self.attacks) if line.source == self.proxy else None
        if request:
            return request
        for form in self.forms:
            found = form.read(line, self.hosts)
            if found:
                return replace(found, known=True)
        views = (form.read(line, self.hosts) for form in self.views)
        return next(filter(None, views), line)

    @staticmethod
    def _reported(line: Line) -> Line | None:
        try:
            said = json.loads(line.text)
            return replace(
                line,
                application=str(said["application"])[:LONGEST_FACT],
                text=str(said["text"]),
                facts={name: str(said[name]) for name in REPORTED if name in said},
                known=True,
            )
        except (ValueError, KeyError, TypeError, RecursionError):
            return None

    def _allowed(self, line: Line) -> list[str]:
        if line.cut or line.source == self.watcher:
            return []
        parts = line.text.split("\n")
        if self.profiles.get(line.application, self.default) == FULL:
            return parts
        return parts[:1] if line.known else []

    def payload(self, line: Line) -> bytes | None:
        """
        Args:
            line: a line of an application.

        Returns:
            What the agent sends: the redacted line with the name of its
            application, short enough for one message of the agent. ``None``
            when the profile of the application keeps the line on the host.
        """
        allowed = self._allowed(line)
        if not allowed:
            return None
        text = "\n".join(
            redact.redact(part, self.replacement, self.rules) for part in allowed
        )
        said = {"application": line.application, "source": line.source, **line.facts}
        origin = {name: fact[:LONGEST_FACT] for name, fact in said.items()}
        while True:
            event = {"infinito": origin, "time": line.time, "message": text}
            payload = json.dumps(event, ensure_ascii=False).encode(errors="replace")
            if len(payload) <= PAYLOAD_BYTES:
                return payload
            text = text[: len(text) // 2]


@dataclass
class State:
    """
    Args:
        path: the file that tells the health check what passed the service.
        applications: how many lines of each application were received, sent,
            withheld and failed.
    """

    path: Path
    applications: dict[str, Counter[str]] = field(default_factory=dict)
    changed: bool = True

    def count(self, application: str, what: str) -> None:
        self.applications.setdefault(application, Counter())[what] += 1
        self.changed = True

    def write(self) -> None:
        if not self.changed:
            return
        content = {
            name: {what: counted[what] for what in COUNTED}
            for name, counted in sorted(self.applications.items())
        }
        beside = self.path.with_suffix(".new")
        beside.write_text(json.dumps({"applications": content}), encoding="utf-8")
        beside.replace(self.path)
        self.changed = False


def times_of(paths: Iterable[Path]) -> dict[Path, int]:
    """
    Args:
        paths: files of the service.

    Returns:
        When each of them was written, 0 for one that is gone.
    """
    return {path: path.stat().st_mtime_ns if path.exists() else 0 for path in paths}


class Relay:
    """
    Args:
        source: the datagram socket the log collector writes to.
        stopped: a descriptor that is readable once the service has to end.
        settings: those of :class:`Filter`, and the ``queue`` of the agent, the
            ``wait`` file it holds while it has no manager, the ``state`` file
            and the seconds between two tries (``pause``).
    """

    def __init__(
        self, source: socket.socket, stopped: int, settings: Mapping[str, Any]
    ) -> None:
        self.source = source
        self.stopped = stopped
        self.filter = Filter(settings)
        self.queue = settings["queue"]
        self.offline = Path(settings["wait"])
        self.pause = settings["pause"]
        self.state = State(Path(settings["state"]))
        self.agent: socket.socket | None = None
        self.refused = ""

    def _ends(self, seconds: float) -> bool:
        return bool(select.select([self.stopped], [], [], seconds)[0])

    def _taken(self, payload: bytes) -> bool:
        if self.offline.exists():
            return False
        try:
            if self.agent is None:
                self.agent = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
                self.agent.connect(self.queue)
            self.agent.sendall(QUEUE_PREFIX + payload)
        except OSError as error:
            if self.agent is not None:
                self.agent.close()
            self.agent = None
            if str(error) != self.refused:
                self.refused = str(error)
                print(f"the agent takes no line: {error}", file=sys.stderr)
            return False
        self.refused = ""
        return True

    def _hand_over(self, payload: bytes) -> bool:
        while not self._taken(payload):
            self.state.write()
            if self._ends(self.pause):
                return False
        return True

    def take(self, datagram: bytes) -> None:
        """
        Args:
            datagram: one journal entry as the log collector of the agent writes it.
        """
        line = self.filter.read(datagram, datetime.now(UTC))
        if line is None:
            self.state.count(NONE, FAILED)
            return
        self.state.count(line.application, RECEIVED)
        payload = self.filter.payload(line)
        if payload is None:
            self.state.count(line.application, WITHHELD)
        elif self._hand_over(payload):
            self.state.count(line.application, SENT)
        else:
            self.state.count(line.application, FAILED)

    def run(self, written: Mapping[Path, int]) -> None:
        """
        Args:
            written: the files the service started with and when each was
                written; it ends once one of them is another one, before it
                takes the next line.
        """
        due = 0.0
        while True:
            ready = select.select([self.source, self.stopped], [], [], self.pause)[0]
            if self.stopped in ready or times_of(written) != written:
                break
            if self.source in ready:
                self.take(self.source.recv(DATAGRAM_BYTES))
            if monotonic() >= due:
                self.state.write()
                due = monotonic() + self.pause
        self.state.write()


def main(argv: list[str]) -> int:
    """
    Args:
        argv: ``[program, settings_json_path]``.

    Returns:
        The exit code.
    """
    if len(argv) != 2:
        print("usage: relay.py SETTINGS_JSON", file=sys.stderr)
        return 2
    written = times_of((Path(argv[1]), Path(__file__), Path(redact.__file__)))
    settings = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    ended, end = socket.socketpair()
    signal.signal(signal.SIGTERM, lambda *_: end.close())
    with socket.socket(fileno=sys.stdin.fileno()) as source:
        Relay(source, ended.fileno(), settings).run(written)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
