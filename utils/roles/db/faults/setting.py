from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.roles.db.faults.clients import WRITER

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
FAULTS = (*SERVER_FAULTS, TWO, POD, MOVE, CHANGE, ENTRY, LOSS)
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
        hits: whose server a fault of one server hits, one of ``HITS``.
        behind: the text of ``fall_behind.sh``, for a replica that misses the
            last writes when the fault comes, or nothing.
        change: the program of a planned change, for the fault ``change``.
        pairs: how many pairs of clients hold a connection through the proxy.
        sources: what the records of a round are read with.
        targets: the seconds each fault may take, by the fault.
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

    def target(self, fault: str) -> int | None:
        """
        Args:
            fault: one of ``FAULTS``.

        Returns:
            The seconds the clients may wait, None for the fault that nobody
            waits for.
        """
        return None if fault == LOSS else self.targets[fault]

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
            change may leave it alone, so there a closed connection tells.
        """
        if fault in SERVER_FAULTS:
            return self.hits == WRITER
        if fault == CHANGE:
            return any("closed" in seen for seen in held.values())
        return fault in (TWO, POD, MOVE)
