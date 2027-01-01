# covers: roles/sys-svc-engine/files/python/infinito_elector/sealed.py
from __future__ import annotations

import random
import threading
import unittest
from dataclasses import dataclass, field

from infinito_elector_src.mariadb_seed import backup_argv
from infinito_elector_src.roles import RestartRequired, RoleError
from infinito_elector_src.sealed import (
    FENCE_SECONDS,
    PATIENCE_SECONDS,
    SILENT_ENGINE_SECONDS,
    SealedElector,
    SealedRole,
)

from . import _world
from ._world import HOSTS, LEASE, TICK

DIVERGED = 60
WAIT = 10
PAUSES = "--safe-slave-backup" in backup_argv(
    "mysql", "/socket", replica=True, pausing=False
)


@dataclass(frozen=True)
class Entry:
    """One write in a log. Two with the same mark are the same one for an engine,
    also when their clients wrote something else."""

    term: int
    host: str
    number: int
    write: int = field(compare=False)


class Engine(SealedRole):
    """What semi-synchronous replication does with a write, in memory.

    A write is confirmed once this engine hears that a replica has it. One that
    nobody confirms blocks the engine and is dropped by a restart, while the
    replica keeps it. A replica asks its writer for what follows its own newest
    entry. When the writer has none for a while, it takes a new copy. One without a
    volume is empty: it says so and asks for a copy, which nobody can give while a
    write waits. A replica that
    restarts does not count what it had received, and loses it when it follows or
    opens before it applied that.

    ``mariadb-backup`` can stop a replica from applying as long as it runs. It starts
    that again at its end, but not when it is killed. The server forgets what it
    received and did not apply when this start finds it without a writer.
    """

    def __init__(self, world: World, host: str) -> None:
        self.world = world
        self.host = host
        self.peers = [name for name in HOSTS if name != host]
        self.data: list[Entry] = []
        self.received: list[Entry] = []
        self.source: str | None = None
        self.pending: Entry | None = None
        self.term = 0
        self.diverged = 0
        self.open = False
        self.led = False
        self.alive = True
        self.slow = False
        self.counts = True
        self.empty = False
        self.offering = False
        self.keeps = False
        self.asked = (0, 0.0)
        self.all_empty = 0
        self.waiting: tuple[Entry | None, float] = (None, 0.0)
        self.giving = 0
        self.paused = False

    def restart(self) -> None:
        self.giving, self.paused = 0, False
        if self.keeps:
            self.data = self.log()
        self.keeps, self.offering, self.all_empty = False, False, 0
        self.open, self.led, self.pending, self.source = False, False, None, None
        self.alive, self.counts, self.term = True, not self.received, 0

    def lose_volume(self) -> None:
        self.keeps = False
        self.restart()
        self.data, self.received, self.empty = [], [], True

    def gives_copy(self) -> bool:
        is_whole = self.alive and not self.empty and self.pending is None
        return is_whole and (self.open or self.offering or self.source is not None)

    def give(self, seconds: int) -> None:
        """
        Args:
            seconds: how long the backup of this replica takes.
        """
        self.giving, self.paused = seconds, PAUSES

    def end_copy(self, *, killed: bool = False) -> None:
        self.giving = 0
        if self.paused and not killed:
            self.paused = False
            if self.source is None:
                self.received.clear()

    def said_empty(self, peers: set[str], since: float) -> bool:
        words = self.world.words
        return all(words.get(name, -1.0) > since for name in peers)

    def writes(self) -> list[int]:
        return [entry.write for entry in self.data]

    def log(self) -> list[Entry]:
        return [*self.data, *([self.pending] if self.pending else [])]

    def take_from(self, source: Engine) -> bool:
        """
        Returns:
            Whether this engine has every entry of the log of *source*.
        """
        own, given = [*self.data, *self.received], source.log()
        if own and own[-1] not in given[len(own) - 1 : len(own)]:
            return False
        self.received += given[len(own) :]
        return True

    def replicate(self, source: Engine) -> None:
        self.diverged = 0 if self.take_from(source) else self.diverged + 1
        if self.diverged > DIVERGED and source.open:
            self.data, self.received, self.diverged = list(source.data), [], 0

    def is_ready_to_compete(self) -> bool:
        return self.alive and not self.empty

    def is_writable(self) -> bool:
        if not self.alive:
            raise RoleError("no answer")
        return self.open

    def become_read_only(self) -> None:
        if not self.alive:
            raise RoleError("no answer")
        if self.pending is not None:
            raise RoleError("a commit waits for its confirmation")
        self.open = self.offering = False

    def become_writer(self) -> None:
        self.world.check_opening(self)
        self.source, self.open, self.led = None, True, True
        self.received.clear()

    def recover(self) -> bool:
        self.counts = self.counts or not self.received
        return self.counts

    def seal(self) -> None:
        self.source = None

    def apply(self) -> None:
        if self.giving == 1:
            self.end_copy()
        self.giving = max(0, self.giving - 1)
        if self.received and not self.paused:
            self.data.append(self.received.pop(0))

    def has_applied(self) -> bool:
        return not self.received or not self.counts

    def counted(self) -> list[Entry]:
        return [*self.data, *(self.received if self.counts else [])]

    def rank(self) -> tuple[int, int]:
        return max(((one.term, one.number) for one in self.counted()), default=(0, 0))

    def last_term(self) -> int:
        return self.rank()[0]

    def begin_term(self, term: int) -> None:
        self.term = term

    def peer_ranks(self) -> dict[str, tuple[int, int]]:
        ranks = {}
        for name in self.peers:
            peer = self.world.engines[name]
            if peer.empty or not self.world.reaches(self.host, name):
                continue
            if peer.open:
                raise RoleError(f"{name} still accepts writes")
            if peer.source in (None, self.host) and peer.counts:
                ranks[name] = peer.rank()
        return ranks

    def may_lead(self, ranks, term) -> bool:
        absent = {name for name in self.peers if name not in ranks}
        if len(absent) < 2 or self.all_empty == term:
            return True
        if self.asked[0] != term:
            self.asked = (term, self.world.now)
        self.all_empty = term if self.said_empty(absent, self.asked[1]) else 0
        return self.all_empty == term

    def is_alone(self, ranks) -> bool:
        return len(ranks) == 1

    def offer_copy(self) -> None:
        self.offering = True

    def is_abandoned(self) -> bool:
        write, since = self.waiting
        if self.pending is None or self.pending is not write:
            self.waiting = (self.pending, self.world.now)
            return False
        self.keeps = self.said_empty(set(self.peers), since + WAIT)
        return self.keeps

    def follow(self, writer: str | None) -> None:
        if self.led:
            raise RestartRequired("was the writer")
        self.source = None if self.source != writer else self.source
        if self.source is None and self.has_applied():
            self.source, self.counts, self.diverged = writer, True, 0
            self.received.clear()

    def is_current(self) -> bool:
        return self.source is not None and not self.received


class World(_world.World):
    """The servers with this engine and a client."""

    def __init__(self) -> None:
        super().__init__()
        self.words: dict[str, float] = {}
        self.unheard: set[str] = set()
        self.ended: list[str] = []

    def faults(self) -> tuple[set[str], ...]:
        """Those of every engine, and what a replica says gets lost on its way to
        the writer."""
        return (*super().faults(), self.unheard)

    def engine(self, host: str) -> Engine:
        return Engine(self, host)

    def elector(self, host: str) -> SealedElector:
        def end() -> None:
            self.ended.append(host)
            self.engines[host].alive = False
            self.engines[host].open = False

        return SealedElector(
            self.store.lock(host),
            self.engines[host],
            host,
            clock=self.clock,
            end=end,
        )

    def check_opening(self, engine: Engine) -> None:
        self.openings += 1
        missing = [one for one in self.confirmed if one not in engine.writes()]
        if missing:
            raise AssertionError(f"{engine.host} opens without {missing}")

    def fences(self) -> None:
        for host in HOSTS:
            if host not in self.frozen | self.down | self.mute:
                self.electors[host].fence()

    def write(self, host: str) -> bool:
        engine = self.engines[host]
        if host in self.frozen | self.down or not engine.open:
            return False
        if engine.pending is None:
            self.next_write += 1
            engine.pending = Entry(
                engine.term, host, len(engine.data) + 1, self.next_write
            )
        taken = [
            name
            for name in engine.peers
            if self.engines[name].source == host
            and self.reaches(host, name)
            and self.engines[name].take_from(engine)
        ]
        if set(taken) <= self.unheard:
            return False
        engine.data.append(engine.pending)
        self.confirmed.append(engine.pending.write)
        engine.pending = None
        return True

    def replicate(self) -> None:
        """The fences look before anything is copied."""
        self.fences()
        for engine in self.engines.values():
            if engine.empty:
                self.seed(engine)
            if engine.source and self.reaches(engine.host, engine.source):
                engine.replicate(self.engines[engine.source])
            if engine.alive and not engine.slow and engine.host not in self.down:
                engine.apply()

    def seed(self, engine: Engine) -> None:
        """One request of an empty instance."""
        if engine.host in self.cut | self.frozen | self.down:
            return
        for name in engine.peers:
            donor = self.engines[name]
            if self.reaches(engine.host, name) and donor.gives_copy():
                engine.data, engine.source = list(donor.data), name
                engine.empty = False
                self.electors[engine.host] = self.elector(engine.host)
                return
        if engine.host not in self.no_api:
            self.words[engine.host] = self.now

    def lose_copies(self, writer: str) -> None:
        for host in HOSTS:
            if host != writer:
                self.engines[host].lose_volume()
                self.electors[host] = self.elector(host)


class Settled(unittest.TestCase):
    def setUp(self) -> None:
        self.world = World()
        self.old = self.world.settle()
        self.replicas = [host for host in HOSTS if host != self.old]
        for _ in range(3):
            self.assertTrue(self.world.write(self.old))
            self.world.step()


class TestTakeover(Settled):
    def test_two_replicas_follow_the_first_writer(self) -> None:
        self.assertEqual(
            [self.world.engines[host].source for host in self.replicas],
            [self.old, self.old],
        )
        self.assertTrue(
            all(elector.ready() for elector in self.world.electors.values())
        )

    def test_a_lost_server_moves_the_writer_with_every_confirmed_write(self) -> None:
        self.world.down.add(self.old)
        after = self.world.settle(30)
        self.assertNotEqual(after, self.old)
        self.assertEqual(self.world.engines[after].writes(), self.world.confirmed)

    def test_received_writes_are_applied_before_the_new_writer_opens(self) -> None:
        for host in self.replicas:
            self.world.engines[host].slow = True
        for _ in range(5):
            self.assertTrue(self.world.write(self.old))
        self.world.down.add(self.old)
        self.world.steps(40)
        self.assertIsNone(self.world.writer())
        self.assertIn(self.world.store.holder(), self.replicas)
        for host in self.replicas:
            self.world.engines[host].slow = False
        after = self.world.settle(30)
        self.assertEqual(self.world.engines[after].writes(), self.world.confirmed)

    def test_the_lease_does_not_wander_while_received_writes_are_applied(self) -> None:
        for host in self.replicas:
            self.world.engines[host].slow = True
        self.world.write(self.old)
        self.world.down.add(self.old)
        self.world.steps(30)
        terms = self.world.store.terms()
        self.world.steps(60)
        self.assertEqual(self.world.store.terms(), terms)

    def test_the_replica_with_more_received_writes_takes_over(self) -> None:
        behind, ahead = self.replicas
        self.world.cut.add(behind)
        self.assertTrue(self.world.write(self.old))
        self.world.cut.discard(behind)
        self.world.down.add(self.old)
        self.world.engines[behind].source = None
        self.assertEqual(self.world.settle(40), ahead)

    def test_a_replica_that_still_receives_is_not_ranked(self) -> None:
        first, second = self.replicas
        self.world.no_api.update((self.old, second))
        self.world.steps(LEASE + TICK, stalled=frozenset({self.old}))
        self.assertIsNone(self.world.electors[first].serving_writer() or None)
        self.world.write(self.old)
        self.world.no_api.discard(second)
        after = self.world.settle(40)
        self.assertEqual(
            sorted(self.world.confirmed),
            [
                one
                for one in self.world.engines[after].writes()
                if one in self.world.confirmed
            ],
        )

    def test_the_old_writer_finds_nobody_who_confirms_while_another_opens(self) -> None:
        self.world.mute.add(self.old)
        self.world.cut.add(self.old)
        late: list[bool] = []
        for host in self.replicas:
            engine = self.world.engines[host]
            engine.has_applied = self._with_a_late_write(engine.has_applied, late)
        self.world.steps(LEASE + 4 * TICK)
        self.assertIn(self.world.writer(), self.replicas)
        self.assertFalse(any(late))

    def test_nobody_opens_after_a_question_that_outlived_the_lease(self) -> None:
        for host in self.replicas:
            engine = self.world.engines[host]
            engine.has_applied = self._after_a_lease(engine.has_applied)
        opened = self.world.openings
        self.world.down.add(self.old)
        self.world.steps(60)
        self.assertEqual(self.world.openings, opened)

    def _after_a_lease(self, has_applied):
        def answer() -> bool:
            self.world.now += LEASE
            return has_applied()

        return answer

    def _with_a_late_write(self, has_applied, late):
        def answer() -> bool:
            applied = has_applied()
            self.world.cut.clear()
            late.append(self.world.write(self.old))
            self.world.cut.add(self.old)
            return applied

        return answer

    def test_received_writes_survive_a_restart_of_the_replica(self) -> None:
        away, last = self.replicas
        self.world.cut.add(away)
        self.world.engines[last].slow = True
        self.assertTrue(self.world.write(self.old))
        self.world.cut.discard(away)
        self.world.down.add(self.old)
        self.world.restart(last)
        self.world.steps(20)
        self.world.engines[last].slow = False
        self.assertEqual(self.world.settle(60), last)

    def test_two_lost_servers_leave_nobody_who_confirms(self) -> None:
        self.world.down.update(self.replicas)
        self.assertFalse(self.world.write(self.old))
        self.world.steps(120)
        self.assertFalse(self.world.write(self.old))

    def test_a_writer_that_comes_back_follows_the_new_one(self) -> None:
        self.world.cut.add(self.old)
        self.world.write(self.old)
        self.world.steps(60)
        after = self.world.writer()
        for _ in range(4):
            self.world.write(after)
            self.world.step()
        self.world.cut.discard(self.old)
        self.world.steps(60)
        self.assertEqual(self.world.writer(), after)
        self.assertEqual(
            self.world.engines[self.old].data, self.world.engines[after].data
        )

    def test_a_planned_move_needs_no_expired_lease(self) -> None:
        self.world.electors[self.old].step_down()
        self.world.down.add(self.old)
        self.world.steps(6)
        self.assertIn(self.world.writer(), self.replicas)

    def test_an_instance_alone_opens_only_when_the_others_are_empty(self) -> None:
        self.world.down.update((self.old, self.replicas[0]))
        alone = self.world.engines[self.replicas[1]]
        self.world.steps(120)
        self.assertIsNone(self.world.writer())
        self.world.lose_copies(alone.host)
        self.world.down.clear()
        self.assertEqual(self.world.settle(40), alone.host)

    def test_too_few_instances_do_not_block_the_others_for_ever(self) -> None:
        first, second = self.replicas
        self.world.engines[first].peer_ranks = dict
        self.world.down.add(self.old)
        self.world.steps(LEASE + 2 * TICK, stalled=frozenset({second}))
        self.assertEqual(self.world.store.holder(), first)
        self.assertIsNone(self.world.writer())
        self.world.steps(PATIENCE_SECONDS + 4 * TICK)
        self.assertEqual(self.world.writer(), second)


class TestLostCopies(Settled):
    """Both replicas lose their volumes."""

    def write_for(self, seconds: int) -> int:
        """
        Args:
            seconds: how long an app writes once a second.

        Returns:
            After how many of them a write was confirmed again, 0 without one.
        """
        first = 0
        for second in range(1, seconds + 1):
            confirmed = [self.world.write(host) for host in HOSTS]
            first = first or second * any(confirmed)
            self.world.step()
        return first

    def test_an_app_that_writes_goes_on_without_a_person(self) -> None:
        self.world.lose_copies(self.old)
        before = [*self.world.confirmed]
        self.assertIn(self.write_for(120), range(WAIT, 60))
        self.assertGreater(len(self.world.confirmed), len(before) + 30)
        self.world.steps(3 * TICK)
        held = [self.world.engines[host].writes() for host in HOSTS]
        self.assertEqual(held[0], held[1])
        self.assertEqual(held[0], held[2])
        self.assertEqual([self.old], self.world.ended)

    def test_nobody_opens_as_long_as_there_is_only_one_copy(self) -> None:
        self.world.write(self.old)
        self.world.step()
        openings = self.world.openings
        self.world.lose_copies(self.old)
        self.world.cut.update(self.replicas)
        self.world.restart(self.old)
        self.write_for(60)
        self.assertEqual(openings, self.world.openings)
        self.world.cut.clear()
        self.assertGreater(self.write_for(60), 0)

    def test_without_a_write_they_copy_the_open_writer(self) -> None:
        openings = self.world.openings
        self.world.lose_copies(self.old)
        self.assertEqual(self.old, self.world.settle(30))
        self.assertEqual(([], openings), (self.world.ended, self.world.openings))
        self.assertTrue(self.world.write(self.old))

    def test_replicas_that_are_only_away_end_no_writer(self) -> None:
        first, second = self.replicas
        for away in (self.world.down, self.world.cut):
            with self.subTest(away=len(self.world.faults())):
                away.update(self.replicas)
                self.write_for(9)
                away.clear()
                self.world.restart(first)
                self.world.restart(second)
                self.world.steps(20)
        self.world.engines[first].lose_volume()
        self.world.down.add(second)
        self.world.write(self.old)
        self.write_for(60)
        self.assertEqual([], self.world.ended)


class TestCopyOfAReplica(Settled):
    """One replica gives its copy to an instance that is empty while the writer is
    lost with its server."""

    COPY_SECONDS = 40

    def setUp(self) -> None:
        super().setUp()
        self.empty, donor = self.replicas
        self.donor = self.world.engines[donor]
        self.world.cut.add(self.empty)
        self.donor.give(self.COPY_SECONDS)
        for _ in range(5):
            self.assertTrue(self.world.write(self.old))
            self.world.step()

    def check(self) -> None:
        self.world.down.add(self.old)
        self.world.cut.discard(self.empty)
        after = self.world.settle(LEASE + self.COPY_SECONDS)
        self.assertEqual(self.world.confirmed, self.world.engines[after].writes())

    def test_what_it_received_meanwhile_is_not_lost(self) -> None:
        self.check()

    def test_a_copy_that_is_ended_leaves_a_replica_that_can_take_over(self) -> None:
        self.donor.end_copy(killed=True)
        self.check()


class TestTerms(Settled):
    """One replica took a write nobody confirmed and is away when the writer starts
    again. The next write gets the same place in the log."""

    def setUp(self) -> None:
        super().setUp()
        self.near, self.far = self.replicas
        self.world.steps(2)
        self.world.cut.add(self.near)
        self.world.unheard.add(self.far)
        self.assertFalse(self.world.write(self.old))
        self.lost = self.world.next_write
        self.world.step()
        self.world.down.add(self.far)
        self.world.restart(self.old)
        self.world.cut.clear()
        self.world.unheard.clear()
        self.leader = self.world.settle(60)
        self.assertTrue(self.world.write(self.leader))

    def test_a_late_replica_does_not_keep_the_write_that_was_dropped(self) -> None:
        self.world.down.clear()
        self.world.restart(self.far)
        self.world.settle(2 * DIVERGED)
        late, now = (self.world.engines[one] for one in (self.far, self.leader))
        self.assertNotIn(self.lost, late.writes())
        self.assertEqual(late.writes(), now.writes())

    def test_a_write_nobody_confirmed_outranks_no_confirmed_one(self) -> None:
        (other,) = {self.old, self.near} - {self.leader}
        self.world.down.clear()
        self.world.down.add(self.leader)
        self.world.restart(self.far)
        self.world.steps(LEASE + 2 * TICK, stalled=frozenset({other}))
        self.assertEqual(self.world.settle(60), other)

    def test_a_lost_count_gives_no_term_a_second_time(self) -> None:
        used = self.world.engines[self.leader].term
        self.assertGreater(used, 1)
        self.world.down.add(self.leader)
        self.world.down.discard(self.far)
        self.world.restart(self.far)
        self.world.store.forget()
        after = self.world.settle(60)
        self.assertGreater(self.world.engines[after].term, used)

    def test_an_engine_opens_for_one_term_only(self) -> None:
        engine = self.world.engines[self.leader]
        elector = self.world.electors[self.leader]
        elector.step_down()
        others = frozenset(HOSTS) - {self.leader}
        self.world.steps(3 * TICK, stalled=others)
        self.assertIsNot(self.world.electors[self.leader], elector)
        self.assertTrue(engine.alive)


class TestFence(unittest.TestCase):
    def setUp(self) -> None:
        self.world = World()
        self.writer = self.world.settle()
        self.engine = self.world.engines[self.writer]

    def test_a_loop_that_hangs_cannot_keep_the_engine_open(self) -> None:
        stalled = frozenset({self.writer})
        self.world.steps(FENCE_SECONDS - TICK, stalled)
        self.assertEqual(self.world.ended, [])
        self.world.steps(TICK + 1, stalled)
        self.assertEqual(self.world.ended, [self.writer])
        self.assertFalse(self.engine.open)

    def test_a_commit_that_waits_cannot_keep_the_engine_open(self) -> None:
        self.world.cut.add(self.writer)
        self.assertFalse(self.world.write(self.writer))
        self.world.steps(LEASE)
        self.assertEqual(self.world.ended, [self.writer])

    def test_a_server_that_wakes_up_is_closed_before_it_does_anything(self) -> None:
        self.world.frozen.add(self.writer)
        self.world.steps(60)
        self.assertNotEqual(self.world.writer(), self.writer)
        self.world.frozen.discard(self.writer)
        self.world.fences()
        self.assertFalse(self.engine.open)

    def test_a_follower_is_never_ended(self) -> None:
        followers = frozenset(HOSTS) - {self.writer}
        self.world.steps(60, stalled=followers)
        self.assertEqual(self.world.ended, [])

    def test_a_writer_whose_engine_is_silent_gives_up(self) -> None:
        self.engine.is_writable = self._silent
        self.world.steps(SILENT_ENGINE_SECONDS + 2 * TICK)
        self.assertEqual(self.world.ended[0], self.writer)

    @staticmethod
    def _silent() -> bool:
        raise RoleError("no answer")

    def test_the_fence_must_come_before_the_lease_ends(self) -> None:
        with self.assertRaises(ValueError):
            SealedElector(None, self.engine, "a", end=print, fence_seconds=LEASE)

    def test_the_loop_ends_with_its_fence(self) -> None:
        stop = threading.Event()
        elector = self.world.electors[self.writer]
        looks: list[float] = []

        def wait(seconds: float) -> None:
            looks.append(seconds)
            stop.set()

        elector.run(stop, wait)
        self.assertEqual(looks, [TICK])
        self.assertFalse(self.engine.open)
        self.assertIsNone(self.world.store.holder())

    def test_a_renewal_that_failed_is_repeated_at_once(self) -> None:
        stop = threading.Event()
        elector = self.world.electors[self.writer]
        looks: list[float] = []

        def wait(seconds: float) -> None:
            looks.append(seconds)
            self.world.no_api.clear()
            if len(looks) == 2:
                stop.set()

        self.world.no_api.add(self.writer)
        elector.run(stop, wait)
        self.assertLess(looks[0], looks[1])


class TestAnyOrderOfFaults(unittest.TestCase):
    """Confirmed writes and random faults. ``World.check_opening`` refuses a
    writer that lacks one of them, ``World.writer`` refuses two writers."""

    def run_one(self, seed: int) -> World:
        return self.check(World(), seed)

    def check(self, world: World, seed: int) -> World:
        world.wander(seed)
        after = world.settle(600)
        self.assertTrue(world.write(after))
        world.steps(3 * TICK)
        held = world.engines[after].writes()
        self.assertLessEqual(set(world.confirmed), set(held))
        for engine in world.engines.values():
            self.assertEqual(engine.writes(), held)
        return world

    def test_no_confirmed_write_is_ever_missing(self) -> None:
        moves = confirmed = 0
        for seed in range(60):
            with self.subTest(seed=seed):
                world = self.run_one(seed)
                moves += world.openings
                confirmed += len(world.confirmed)
        self.assertGreater(moves, 120)
        self.assertGreater(confirmed, 1000)

    def test_nor_when_every_replica_loses_its_volume_meanwhile(self) -> None:
        losses = 0
        for seed in range(60):
            with self.subTest(seed=seed):
                world = World()
                suffer, chance = world.suffer, random.Random(-seed)  # noqa: S311 - repeatable faults, no secret

                def lose(others, world=world, suffer=suffer, chance=chance) -> None:
                    nonlocal losses
                    writer = world.writer()
                    if writer and chance.random() < 0.15:
                        world.lose_copies(writer)
                        losses += 1
                    else:
                        suffer(others)

                world.suffer = lose
                self.check(world, seed)
        self.assertGreater(losses, 60)

    def test_nor_when_a_replica_gives_its_copy_away_meanwhile(self) -> None:
        copies = 0
        for seed in range(60):
            with self.subTest(seed=seed):
                world = World()
                replicate, chance = world.replicate, random.Random(-seed)  # noqa: S311 - repeatable faults, no secret

                def give(world=world, replicate=replicate, chance=chance) -> None:
                    nonlocal copies
                    engine = world.engines[chance.choice(HOSTS)]
                    if engine.source and not engine.giving and chance.random() < 0.1:
                        engine.give(chance.randrange(1, 40))
                        copies += 1
                    elif engine.giving and chance.random() < 0.02:
                        engine.end_copy(killed=True)
                    replicate()

                world.replicate = give
                self.check(world, seed)
        self.assertGreater(copies, 60)


if __name__ == "__main__":
    unittest.main()
