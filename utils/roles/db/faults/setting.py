from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.roles.db.faults.clients import POSTGRES, WRITER

if TYPE_CHECKING:
    from collections.abc import Mapping

    from utils.roles.db.faults.records import Sources

SERVER_FAULTS = {
    "dead": (("cut", "kill"), ("join", "start")),
    "hangs": (("freeze",), ("thaw",)),
    "cut": (("cut",), ("join",)),
}
TWO = "two"
POD = "pod"
MOVE = "move"
CHANGE = "change"
ENTRY = "proxy"
LOSS = "loss"
ALL = "all"
VOLUME = "volume"
COPIES = "copies"
FAULTS = (
    *SERVER_FAULTS,
    TWO,
    POD,
    MOVE,
    CHANGE,
    ENTRY,
    LOSS,
    ALL,
    VOLUME,
    COPIES,
)
PLANNED = (MOVE, CHANGE, ENTRY)
REPLICA = "replica"
HITS = (WRITER, REPLICA)


@dataclass(frozen=True)
class Setting:
    """
    Args:
        application: the role id of the app whose address and login they use.
        image: the image of the engine.
        port: the port of the write endpoint.
        service: the Service of the write endpoint.
        scripts: the text of both client scripts and of their SQL files.
        fault_command: the program that causes a fault of a server. It gets an
            action and the name of the server.
        watch_seconds: how long the clients that hold a connection may take.
        direct: whether they run a second time, without the proxy.
        hits: whose server or volume a fault hits, one of ``HITS``.
        behind: the text of ``fall_behind.sh``, for replicas that lack the last
            writes when the fault comes, or nothing.
        change: the program of a planned change, for the fault ``change``.
        pairs: how many pairs of clients hold a connection through the proxy.
        sources: what the records of a round are read with.
        targets: the seconds each fault may take, by the fault.
        engine: the name of the engine, as the writing client knows it.
        may_lose_s: the seconds of confirmed writes that may be missing after
            the loss of the writer, and after which a writer that is alone
            confirms none.
    """

    application: str
    image: str
    port: int
    service: str
    scripts: Mapping[str, str]
    fault_command: str
    watch_seconds: int
    direct: bool
    sources: Sources
    targets: Mapping[str, int]
    pairs: int = 1
    hits: str = WRITER
    behind: str = ""
    change: str = ""
    engine: str = POSTGRES
    may_lose_s: int = 0

    def target(self, fault: str) -> int | None:
        """
        Args:
            fault: one of ``FAULTS``.

        Returns:
            The seconds the clients may wait, None for the fault that nobody
            waits for.
        """
        return None if fault == LOSS else self.targets[fault]

    def may_lose(self, fault: str) -> int:
        """
        Args:
            fault: one of ``FAULTS``.

        Returns:
            The seconds of confirmed writes that may be missing after it,
            none after a planned change or when the writer lives on.
        """
        lives = fault in (*SERVER_FAULTS, VOLUME) and self.hits != WRITER
        return 0 if lives or fault in (*PLANNED, COPIES) else self.may_lose_s

    def servers(
        self, fault: str, writer_node: str, replicas: Mapping[str, str]
    ) -> list[str]:
        """
        Args:
            fault: one of ``FAULTS``.
            writer_node: the server of the writer.
            replicas: the server of each replica.

        Returns:
            The servers the fault hits.
        """
        first = min(replicas.values())
        if fault == TWO:
            return [writer_node, first]
        if fault in SERVER_FAULTS:
            return [writer_node if self.hits == WRITER else first]
        return []

    def takes_writer(self, fault: str, held: Mapping[str, Mapping[str, int]]) -> bool:
        """
        Args:
            fault: one of ``FAULTS``.
            held: what each client that held a connection printed.

        Returns:
            Whether the fault ends every connection to the writer. A planned
            change or the loss of the other copies may leave it alone, so there
            a closed connection tells.
        """
        if fault in (*SERVER_FAULTS, VOLUME):
            return self.hits == WRITER
        if fault in (CHANGE, COPIES):
            return any("closed" in seen for seen in held.values())
        return fault in (TWO, POD, MOVE, ALL)
