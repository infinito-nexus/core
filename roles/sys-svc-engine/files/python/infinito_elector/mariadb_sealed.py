"""MariaDB for :class:`.sealed.SealedElector`: no received write is thrown away.

MariaDB confirms a commit once a replica has it in its relay log. It throws that
log away at every ``CHANGE MASTER`` and, in GTID mode, at every ``START SLAVE``
of a replica with both threads stopped, so also after each restart. Here a
replica applies its relay log before either of them.

A writer signs its writes with a server id made from the term of its lease. So no
two writes share a GTID, and of two positions the one with the higher id is newer,
whatever the numbers behind them say.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .lock import LockError, silent_peers
from .mariadb import ALONE_MARKER, MariaDBRole, _quote, gtids_of
from .roles import ReseedRequired, RestartRequired, RoleError, run_command
from .sealed import SealedRole

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from .lock import Note

LOG = logging.getLogger("infinito_elector")
STOPPED = "No"
RUNNING = "Yes"
BY_GTID = "Slave_Pos"
ALL_READ = "Slave has read all relay log"
TORN_LOG_ERRNO = "1594"
ACCESS_DENIED_ERRNO = "1045"
NO_ERROR = ("", "0")
EVENTS_PER_LOOK = 2000
FEWEST_EVENTS = 2
UNREADABLE = "ERROR 1220 "
UNKNOWN_SESSION = "ERROR 1094 "
GTID = re.compile(r"\bGTID (\d+)-(\d+)-(\d+)")
IDS_PER_TERM = 10
WAIT_SECONDS = 10


@dataclass(frozen=True, order=True)
class TermPosition:
    """A GTID position ordered by its newest writer, then by its number."""

    server_id: int
    total: int
    text: str = field(compare=False, default="")

    @classmethod
    def parse(cls, text: str) -> TermPosition:
        gtids = gtids_of(text)
        return cls(
            max((server for _, server, _ in gtids), default=0),
            sum(number for *_, number in gtids),
            text.strip(),
        )


class StillOpenError(RoleError):
    """A peer still accepts writes, so this instance must not."""


class SealedMariaDBRole(MariaDBRole, SealedRole):
    """
    Args:
        note: maps a host id to the word "I am empty" of that instance.
        alone_marker: file that lets the next start keep the writes that wait
            for a replica.
        options: what :class:`.mariadb.MariaDBRole` takes. The answers of its
            ``run`` may hold statements of the apps, in any character set. At
            its start the server has an id below ``FIRST_TERM_ID``.
    """

    FIRST_TERM_ID = 1000

    QUERY_POSITION = (
        "SELECT CONCAT(@@GLOBAL.gtid_slave_pos, ';', @@GLOBAL.gtid_binlog_pos)"
    )
    QUERY_SESSIONS = (
        "SELECT CONCAT('user:', HEX(USER)), ID FROM information_schema.PROCESSLIST"
    )
    QUERY_WAITING = (
        "SHOW GLOBAL STATUS WHERE Variable_name IN "
        "('Rpl_semi_sync_master_wait_sessions', 'Rpl_semi_sync_master_yes_tx')"
    )
    Position = TermPosition

    def __init__(
        self,
        *,
        note: Callable[[str], Note],
        alone_marker: str = ALONE_MARKER,
        **options: Any,
    ) -> None:
        super().__init__(**{"run": partial(run_command, errors="replace"), **options})
        self._note = note
        self._asked_at: int | None = None
        self._term = 0
        self._writer_id = 0
        self._led = False
        self._sealed = False
        self._all_empty = False
        self._offering = False
        self._alone_marker = alone_marker
        self._confirmed = ""
        self._waits_since = 0.0
        self._called_at: int | None = None
        self.receiver: Callable[[], str | None] = lambda: None

    def _applied(self, host: str | None = None) -> TermPosition:
        """The newer of what this server wrote and what it took from a writer.
        ``gtid_current_pos`` leaves out what it wrote under another id."""
        return max(
            self.Position.parse(text)
            for text in self._sql(self.QUERY_POSITION, host).split(";")
        )

    def recover(self) -> bool:
        status = self._slave_status()
        if not status or self._is_attached(status):
            return True
        if status["Slave_SQL_Running"] == RUNNING:
            if not status["Slave_SQL_Running_State"].startswith(ALL_READ):
                return False
        elif status["Last_SQL_Errno"] in NO_ERROR:
            place = self._first_missing()
            if place is not None:
                self._apply_from(*place)
                return False
        elif status["Last_SQL_Errno"] != TORN_LOG_ERRNO:
            raise self._unable(status)
        self._sql("STOP SLAVE")
        self._sql("RESET SLAVE ALL")
        return True

    @staticmethod
    def _is_attached(status: Mapping[str, str]) -> bool:
        """Whether the relay log and ``Gtid_IO_Pos`` belong to a replication that
        started after the server did."""
        return status["Using_Gtid"] == BY_GTID and bool(status["Gtid_IO_Pos"])

    def _apply_from(self, file: str, place: int) -> None:
        self._sql(
            f"CHANGE MASTER TO MASTER_USE_GTID=no, RELAY_LOG_FILE={_quote(file)}, "
            f"RELAY_LOG_POS={place}"
        )
        self._sql("START SLAVE SQL_THREAD")

    def _first_missing(self) -> tuple[str, int] | None:
        """
        Returns:
            The relay log file and the place in it of the first write that is
            not applied, ``None`` when there is none. The place that the server
            keeps itself is not safe across a crash. After a gap nothing may be
            applied, and the rank of this instance then tells what it lacks.
        """
        applied = {
            domain: number
            for domain, _server, number in gtids_of(
                self._sql("SELECT @@GLOBAL.gtid_slave_pos")
            )
        }
        for file, place, domain, number in self._received():
            held = applied.get(domain, 0)
            if number > held + 1:
                LOG.error("the relay log goes on at %d after %d", number, held)
                return None
            if number > held:
                return file, place
        return None

    def _received(self) -> Iterator[tuple[str, int, int, int]]:
        """
        Yields:
            The file, the place, the domain and the number of every write in the
            relay log.
        """
        index = Path(f"{self._sql('SELECT @@GLOBAL.relay_log_basename')}.index")
        files = index.read_text(encoding="utf-8").split() if index.exists() else []
        for file in (Path(line).name for line in files):
            for row in self._events(file):
                found = GTID.search(row[5]) if row[2] == "Gtid" else None
                if found:
                    yield file, int(row[1]), int(found[1]), int(found[3])

    def _events(self, file: str) -> Iterator[list[str]]:
        """
        Args:
            file: a relay log.

        Yields:
            The columns of each event up to the end of the file, or up to the one
            that a crash cut off. The server then refuses every look that reaches
            this one. The client writes a tab inside of a statement as ``\\t``, so a
            line without a tab is the rest of a statement and no event.
        """
        place, look = 4, EVENTS_PER_LOOK
        while True:
            try:
                said = self._sql(
                    f"SHOW RELAYLOG EVENTS IN {_quote(file)} FROM {place} LIMIT {look}"
                )
            except RoleError as error:
                if UNREADABLE not in str(error):
                    raise
                if look == FEWEST_EVENTS:
                    LOG.warning("%s ends within an event behind %d", file, place)
                    return
                look = max(FEWEST_EVENTS, look // 2)
                continue
            rows = [line.split("\t") for line in said.splitlines() if "\t" in line]
            yield from rows
            if len(rows) < look:
                return
            place = int(rows[-1][1])

    def seal(self) -> None:
        status = self._slave_status()
        is_stopped = status.get("Slave_IO_Running") == STOPPED
        if status and not (self._sealed and is_stopped):
            self._sql("STOP SLAVE IO_THREAD")
        self._sealed, self._following = True, None

    def has_applied(self) -> bool:
        """
        Raises:
            RoleError: the applying thread has stopped before the end.
        """
        status = self._slave_status()
        if not status or not status["Gtid_IO_Pos"]:
            return True
        received = _quote(status["Gtid_IO_Pos"])
        if self._sql(f"SELECT MASTER_GTID_WAIT({received}, 0)") == "0":
            return True
        if status["Slave_SQL_Running"] != RUNNING:
            raise RoleError(f"the replica stopped applying: {status['Last_SQL_Error']}")
        return False

    def follow(self, writer: str | None) -> None:
        """Receive from *writer*, once everything from the writer before is applied.

        Raises:
            RestartRequired: this instance was the writer. Its recovery drops
                the writes that no replica confirmed.
            ReseedRequired: this instance cannot apply what it received. It
                keeps that until another one has given it a new copy.
            RoleError: *writer* is not a configured peer.
        """
        if writer is None or writer == self._following:
            return
        if writer not in self.peers:
            raise RoleError(f"lease holder {writer!r} is not a configured peer")
        if self._led:
            raise RestartRequired(
                f"{self.host_id} was the writer; restarting so recovery drops the "
                "writes no replica confirmed"
            )
        self.seal()
        self._check_applying(self._slave_status())
        if not self.has_applied():
            return
        self._sql("STOP SLAVE")
        self._sql(f"SET GLOBAL gtid_slave_pos = {_quote(self._applied().text)}")
        self._sealed = False
        self._replicate_from(writer)

    def _unable(self, status: Mapping[str, str]) -> ReseedRequired:
        return ReseedRequired(
            f"{self.host_id} cannot apply what it received: "
            f"{status['Last_SQL_Error'][:200]}"
        )

    def _check_applying(self, status: Mapping[str, str]) -> None:
        if status.get("Last_SQL_Errno", "") not in NO_ERROR:
            raise self._unable(status)

    def watch(self) -> None:
        """Beside the divergence, repair what a changed password or a write that
        cannot be applied leaves behind."""
        super().watch()
        if self._following is None:
            return
        status = self._slave_status()
        if status.get("Last_IO_Errno") == ACCESS_DENIED_ERRNO:
            self.seal()
        self._check_applying(status)

    def is_current(self) -> bool:
        status = self._slave_status()
        return (
            status.get("Slave_IO_Running") == RUNNING
            and status.get("Slave_SQL_Running") == RUNNING
            and status.get("Seconds_Behind_Master") == "0"
        )

    def peer_ranks(self) -> dict[str, TermPosition]:
        """
        Returns:
            The rank of each peer that receives from nobody but this instance.

        Raises:
            StillOpenError: a peer accepts writes.
        """
        ranks: dict[str, TermPosition] = {}
        for peer in self.peers:
            try:
                ranks[peer] = self._sealed_position(self._address(peer))
            except StillOpenError:
                raise
            except RoleError as error:
                LOG.info("%s cannot be ranked: %s", peer, error)
        return ranks

    def _sealed_position(self, host: str) -> TermPosition:
        if self._sql("SELECT @@GLOBAL.read_only", host) in ("0", "OFF"):
            raise StillOpenError(f"{host} still accepts writes")
        status = self._slave_status(host)
        if status:
            if not self._is_attached(status):
                raise RoleError(f"{host} has not applied what it received")
            mine = status["Master_Host"] == self._address(self.host_id)
            if status["Slave_IO_Running"] != STOPPED and not mine:
                raise RoleError(f"{host} may still receive from the old writer")
        received = self.Position.parse(status.get("Gtid_IO_Pos", ""))
        return max(self._applied(host), received)

    def may_lead(self, ranks: Mapping[str, Any], term: int) -> bool:
        """
        A confirmed write is on the writer and on one replica. So one instance
        may stay out of the ranking, and more only when each of them said, after
        this one asked, that it holds nothing. That holds for the whole term,
        because an empty instance gets data from this one alone.
        """
        absent = [peer for peer in self.peers if peer not in ranks]
        if len(absent) < 2:
            return True
        if term != self._term:
            self._term, self._asked_at, self._all_empty = term, None, False
        if self._all_empty:
            return True
        try:
            self._asked_at, silent = silent_peers(absent, self._note, self._asked_at)
        except LockError as error:
            raise RoleError(f"nobody can be asked: {error}") from error
        self._all_empty = not silent
        return self._all_empty

    def is_alone(self, ranks: Mapping[str, Any]) -> bool:
        return bool(self.peers) and len(ranks) == 1

    def offer_copy(self) -> None:
        """The copy starts at ``gtid_current_pos``. After a restart that leaves out
        the writes this server signed with the id of an earlier term."""
        if self._offering:
            return
        applied = self._applied()
        self._sql("STOP SLAVE")
        self._sql("RESET SLAVE ALL")
        self._sql(f"SET GLOBAL gtid_slave_pos = {_quote(applied.text)}")
        self._offering = True
        LOG.warning("no other instance holds a copy; closed until one has taken it")

    def donor_kind(self) -> str | None:
        return "writer" if self._offering else super().donor_kind()

    def is_abandoned(self) -> bool:
        """An instance that receives the copy of this one is as empty as one that
        says so: it gave up what it had, and a waiting write holds the copy up."""
        try:
            waiting, confirmed = (
                line.split("\t")[1]
                for line in sorted(self._sql(self.QUERY_WAITING).splitlines())
            )
            now = self._clock()
            if waiting == "0" or confirmed != self._confirmed:
                self._confirmed, self._waits_since = confirmed, now
                self._called_at = None
                return False
            if now - self._waits_since < WAIT_SECONDS:
                return False
            receiver = self.receiver()
            asked = [peer for peer in self.peers if peer != receiver]
            self._called_at, silent = silent_peers(asked, self._note, self._called_at)
        except (RoleError, LockError) as error:
            LOG.warning("cannot tell whether a write waits: %s", error)
            return False
        if silent:
            return False
        Path(self._alone_marker).touch()
        return True

    def last_term(self) -> int:
        return max(0, (self._position().server_id - self.FIRST_TERM_ID) // IDS_PER_TERM)

    def begin_term(self, term: int) -> None:
        place = sorted([self.host_id, *self.peers]).index(self.host_id)
        first = self.FIRST_TERM_ID + IDS_PER_TERM * term
        self._writer_id = first + place % IDS_PER_TERM

    def _end_sessions(self) -> None:
        """End every session that could write. A session keeps the server id with
        which it began."""
        harmless = {
            f"user:{name.encode().hex().upper()}"
            for name in (
                *("system user", "event_scheduler"),
                *(self._local_user, self._repl_user),
            )
        }
        for row in self._sql(self.QUERY_SESSIONS).splitlines():
            user, session = row.split("\t")
            if user in harmless:
                continue
            try:
                self._sql(f"KILL {session}")
            except RoleError as error:
                if UNKNOWN_SESSION not in str(error):
                    raise

    def become_read_only(self) -> None:
        """Refuse the writes of an administrator too, once this instance was open.
        What it wrote now would be on no other instance."""
        self._offering = False
        if self._led:
            self._sql("SET GLOBAL read_only = 'NO_LOCK_NO_ADMIN'")
        else:
            super().become_read_only()

    def become_writer(self) -> None:
        """
        Raises:
            RoleError: the relay log no longer holds every received write. From
                then on this instance is ranked by what it applied.
        """
        applied = self._applied()
        if self._claimed is not None and applied < self._claimed:
            self._relay_lost = True
            raise RoleError(
                f"applied {applied.text or 'nothing'}, but received {self._claimed.text}"
            )
        self._sql("STOP SLAVE")
        self._sql("RESET SLAVE ALL")
        self._following, self._led, self._offering = None, True, False
        self._sql(f"SET GLOBAL gtid_slave_pos = {_quote(applied.text)}")
        self._sql(f"SET GLOBAL server_id = {self._writer_id}")
        self._end_sessions()
        self._sql("SET GLOBAL rpl_semi_sync_master_enabled = 1")
        self._sql("SET GLOBAL read_only = 0")
