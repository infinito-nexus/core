"""Three servers, one lease and the faults between them, for any engine."""

from __future__ import annotations

import abc
import random
from typing import TYPE_CHECKING, Any

from infinito_elector_src.elector import FatalError
from infinito_elector_src.roles import RestartRequired

from ._store import Store

if TYPE_CHECKING:
    from infinito_elector_src.elector import Elector

HOSTS = ("a", "b", "c")
LEASE = 15
TICK = 2


class World(abc.ABC):
    """The servers and the faults. A class per engine adds what a write is."""

    def __init__(self) -> None:
        self.now = 0.0
        self.store = Store(LEASE, self.clock, self.is_away)
        self.engines = {host: self.engine(host) for host in HOSTS}
        self.electors = {host: self.elector(host) for host in HOSTS}
        self.no_api: set[str] = set()
        self.cut: set[str] = set()
        self.frozen: set[str] = set()
        self.down: set[str] = set()
        self.mute: set[str] = set()
        self.confirmed: list[int] = []
        self.next_write = 0
        self.openings = 0

    @abc.abstractmethod
    def engine(self, host: str) -> Any:
        """The engine of one server."""

    @abc.abstractmethod
    def elector(self, host: str) -> Elector:
        """The election program beside it, as it is after a start."""

    @abc.abstractmethod
    def replicate(self) -> None:
        """What the instances copy within one second."""

    @abc.abstractmethod
    def write(self, host: str) -> bool:
        """
        Returns:
            Whether the client got the confirmation.
        """

    def is_away(self, host: str) -> bool:
        return host in self.no_api | self.cut

    def clock(self) -> float:
        return self.now

    def faults(self) -> tuple[set[str], ...]:
        """The store is out of reach, the network is cut, the server hangs, the
        server is dead, the program hangs while its engine goes on."""
        return self.no_api, self.cut, self.frozen, self.down, self.mute

    def reaches(self, one: str, other: str) -> bool:
        away = self.cut | self.frozen | self.down
        return one not in away and other not in away and self.engines[other].alive

    def restart(self, host: str) -> None:
        self.engines[host].restart()
        self.electors[host] = self.elector(host)

    def tick(self, host: str) -> None:
        if host in self.frozen | self.down | self.mute:
            return
        if not self.engines[host].alive:
            self.restart(host)
            return
        try:
            self.electors[host].tick()
        except (RestartRequired, FatalError):
            self.restart(host)

    def step(self, stalled: frozenset[str] = frozenset()) -> None:
        """One second: the instances replicate, and the loops that do not hang
        run once every ``TICK`` seconds."""
        self.now += 1
        self.replicate()
        for number, host in enumerate(HOSTS):
            if (int(self.now) + number) % TICK == 0 and host not in stalled:
                self.tick(host)

    def steps(self, seconds: int, stalled: frozenset[str] = frozenset()) -> None:
        for _ in range(seconds):
            self.step(stalled)

    def writer(self) -> str | None:
        found = [host for host in HOSTS if self.electors[host].serving_writer()]
        if len(found) > 1:
            raise AssertionError(f"{found} all serve writes")
        return found[0] if found else None

    def settle(self, seconds: int = 60) -> str:
        self.steps(seconds)
        writer = self.writer()
        if writer is None:
            raise AssertionError("nobody serves writes")
        return writer

    def suffer(self, chance: random.Random) -> None:
        """
        Args:
            chance: picks the server and the fault that comes or goes.
        """
        host = chance.choice(HOSTS)
        away = chance.choice(self.faults())
        if host in away:
            away.discard(host)
        elif chance.random() < 0.6:
            away.add(host)
        if away is self.down:
            self.restart(host)

    def wander(self, seed: int, seconds: int = 400) -> None:
        """
        Args:
            seed: names one order of random faults and writes.
            seconds: how long it lasts. No fault is left afterwards.
        """
        chance = random.Random(seed)  # noqa: S311 - repeatable faults, no secret
        self.settle()
        for _ in range(seconds):
            if chance.random() < 0.12:
                self.suffer(chance)
            for host in HOSTS:
                self.engines[host].slow = chance.random() < 0.3
            self.step(frozenset(host for host in HOSTS if chance.random() < 0.15))
            for host in chance.sample(HOSTS, 3):
                if chance.random() < 0.7:
                    self.write(host)
            self.writer()
        for away in self.faults():
            away.clear()
        for engine in self.engines.values():
            engine.slow = False
