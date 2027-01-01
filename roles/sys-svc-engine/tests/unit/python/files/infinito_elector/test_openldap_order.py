# covers: roles/sys-svc-engine/files/python/infinito_elector/elector.py roles/sys-svc-engine/files/python/infinito_elector/openldap.py
"""Why OpenLDAP does without the count of terms that MariaDB puts into its writes.

MariaDB numbers its writes, so one that nobody confirmed and a later one of another
writer can stand at the same place. The place of a write in OpenLDAP is a moment and
the instance that took it, and no later writer opens within the time of a Lease.
"""

from __future__ import annotations

import unittest
from dataclasses import dataclass, field

from infinito_elector_src.elector import Elector
from infinito_elector_src.openldap import OpenLDAPRole
from infinito_elector_src.roles import RoleError

from . import _world
from ._world import HOSTS, LEASE

LOSS_SECONDS = 10
LAG_SECONDS = 3
RUNS = 60


@dataclass(frozen=True, order=True)
class Change:
    """One write as slapd orders it.

    Args:
        stamp: the moment and the number of the write.
        host: the instance that took it.
        write: what the client wrote.
        at: the moment alone.
        alone: whether no other instance was in reach.
    """

    stamp: str
    host: str
    write: int = field(compare=False)
    at: float = field(compare=False)
    alone: bool = field(compare=False)


class Directory:
    """What syncrepl between equal providers does with a write, in memory.

    A write is confirmed at once and stays through a restart. Every instance asks
    each other one for what it lacks of each writer. It answers the programs that
    the election starts.
    """

    def __init__(self, world: World, host: str) -> None:
        self.world = world
        self.host = host
        self.held: list[Change] = []
        self.read_only = True
        self.alive = True
        self.slow = False
        self.waited = 0

    def restart(self) -> None:
        self.read_only, self.alive = True, True

    def newest(self) -> dict[str, str]:
        return {one.host: one.stamp for one in sorted(self.held)}

    def take_from(self, other: Directory) -> None:
        known = self.newest()
        self.held += [
            one for one in sorted(other.held) if one.stamp > known.get(one.host, "")
        ]

    def answer(self, argv: list[str], stdin: str | None) -> str:
        if argv[0] == "ldapmodify":
            self.read_only = "olcReadOnly: TRUE" in (stdin or "")
            return ""
        if argv[-1] == "olcReadOnly":
            return f"olcReadOnly: {str(self.read_only).upper()}\n"
        place = argv[argv.index("-H") + 1].removeprefix("ldap://")
        asked = self if place == "ldapi:///" else self.world.engines[place]
        if asked is not self and not self.world.reaches(self.host, asked.host):
            raise RoleError("Can't contact LDAP server (-1)")
        return "".join(
            f"contextCSN: {stamp}#{host}\n" for host, stamp in asked.newest().items()
        )


class World(_world.World):
    """The servers with this engine, and a client that writes through the proxy,
    which asks each program whether it is the writer."""

    def __init__(self) -> None:
        self.taken: list[Change] = []
        self.last: str | None = None
        super().__init__()

    def engine(self, host: str) -> Directory:
        return Directory(self, host)

    def elector(self, host: str) -> Elector:
        role = OpenLDAPRole(
            host_id=host,
            peers=HOSTS,
            database_dn="olcDatabase={1}mdb,cn=config",
            suffix="dc=example",
            peer_url=lambda peer: f"ldap://{peer}",
            bind_dn="cn=replica",
            bind_password_file="/dev/null",
            run=lambda argv, stdin: self.engines[host].answer(list(argv), stdin),
        )
        return Elector(
            self.store.lock(host),
            role,
            host,
            clock=self.clock,
            lease_seconds=LEASE,
        )

    def replicate(self) -> None:
        for engine in self.engines.values():
            engine.waited = engine.waited + 1 if engine.slow else LAG_SECONDS
            if engine.waited < LAG_SECONDS:
                continue
            engine.waited = 0
            for peer in HOSTS:
                if peer != engine.host and self.reaches(engine.host, peer):
                    engine.take_from(self.engines[peer])

    def write(self, host: str) -> bool:
        engine = self.engines[host]
        gone = host in self.frozen | self.down
        if gone or engine.read_only or not self.electors[host].serving_writer():
            return False
        self.next_write += 1
        near = [one for one in HOSTS if one != host and self.reaches(one, host)]
        change = Change(
            f"{self.now:08.1f}#{self.next_write:06d}",
            host,
            self.next_write,
            self.now,
            not near,
        )
        engine.held.append(change)
        self.taken.append(change)
        self.confirmed.append(change.write)
        return True

    def lacks(self, host: str) -> list[Change]:
        return [one for one in self.taken if one not in self.engines[host].held]

    def step(self, stalled: frozenset[str] = frozenset()) -> None:
        super().step(stalled)
        writer = self.writer()
        if writer in (None, self.last):
            return
        self.last = writer
        self.openings += 1
        late = [one.at for one in self.lacks(writer) if not one.alone]
        if late and late[-1] - late[0] > LOSS_SECONDS:
            raise AssertionError(f"{writer} opens without the writes of {late}")


class TestOrderOfWrites(unittest.TestCase):
    def setUp(self) -> None:
        self.world = World()
        self.old = self.world.settle()
        self.assertTrue(self.world.write(self.old))
        self.world.steps(LAG_SECONDS)
        self.world.cut.add(self.old)
        self.assertTrue(self.world.write(self.old))
        (self.unseen,) = self.world.taken[1:]
        self.after = self.world.settle(2 * LEASE)
        self.assertTrue(self.world.write(self.after))
        self.world.steps(LAG_SECONDS)

    def test_a_write_nobody_has_and_the_next_one_differ_in_their_place(self) -> None:
        later = self.world.taken[-1]
        self.assertNotEqual(self.old, self.after)
        self.assertEqual([self.unseen], self.world.lacks(self.after))
        self.assertGreater(later, self.unseen)

    def test_the_former_writer_is_no_candidate_before_it_has_the_next_one(self) -> None:
        self.world.down.add(self.after)
        self.world.cut.clear()
        role = self.world.electors[self.old].role
        self.assertFalse(role.is_ready_to_compete())
        self.world.steps(LAG_SECONDS)
        self.assertTrue(role.is_ready_to_compete())
        for host in {*HOSTS} - {self.after}:
            self.assertEqual([], self.world.lacks(host))


class TestAnyOrderOfFaults(unittest.TestCase):
    """``World.writer`` refuses two writers, ``World.step`` a writer that lacks more
    than the last seconds of what another instance could have copied."""

    def test_every_write_is_everywhere_in_the_end(self) -> None:
        openings = confirmed = 0
        for seed in range(RUNS):
            with self.subTest(seed=seed):
                world = World()
                world.wander(seed)
                world.settle(8 * LEASE)
                openings += world.openings
                confirmed += len(world.confirmed)
                for host in HOSTS:
                    self.assertEqual([], world.lacks(host))
        self.assertGreater(openings, RUNS)
        self.assertGreater(confirmed, 1000)


if __name__ == "__main__":
    unittest.main()
