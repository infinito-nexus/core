# covers: roles/svc-db-redis/files/shell/kubernetes/**
"""Three real Redis servers and Sentinels, driven by the programs of the pods."""

from __future__ import annotations

import shutil
import signal
import tempfile
import time
import unittest
from pathlib import Path

from tests.utils.wait import within

from ._cluster import Cluster, Instance

STARTED = 40
SWITCHED = 45
QUIET = 12
LONG_AWAY = 28
WOKEN = 90


@unittest.skipUnless(shutil.which("redis-server"), "needs a redis-server")
class TestRealServers(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cluster = Cluster(Path(folder.name))
        self.addCleanup(self.cluster.kill)

    def _writer(self, seconds: float = STARTED, *among: Instance) -> Instance:
        def able() -> Instance | None:
            for item in among:
                item.revive()
            return self.cluster.able(among or None)

        found = within(seconds, able)
        if not isinstance(found, Instance):
            self.fail(f"no writer within {seconds} s\n{self.cluster.logs()}")
        return found

    def _whole(self) -> None:
        def whole() -> bool:
            return all(
                (item.folder / "complete").exists() and item.run("ready.sh") == 0
                for item in self.cluster.instances
            )

        self.assertTrue(within(STARTED, whole), self.cluster.logs())

    def _filled(self) -> Instance:
        self.cluster.start()
        writer = self._writer()
        self._whole()
        self.assertEqual("OK", writer.ask("SET", "number", "7"))
        self.assertEqual("2", writer.ask("WAIT", "2", "3000"))
        return writer

    def test_the_first_start_has_one_writer(self) -> None:
        self.cluster.start()
        writer = self._writer()
        self._whole()
        self.assertEqual([writer], self.cluster.writers())

    def test_no_instance_starts_empty_while_another_one_is_missing(self) -> None:
        first, second, _third = self.cluster.instances
        first.start()
        second.start()
        within(QUIET, self.cluster.writers)
        self.assertEqual([], self.cluster.writers(), self.cluster.logs())

    def test_all_start_at_once_and_the_data_is_there(self) -> None:
        self._filled()
        self.cluster.kill()
        self.cluster.start()
        self.assertEqual("7", self._writer().ask("GET", "number"))

    def test_the_writer_lost_its_disk_and_all_start_at_once(self) -> None:
        lost = self._filled()
        self.cluster.kill()
        lost.lose_disk()
        self.cluster.start()
        writer = self._writer(SWITCHED)
        self.assertIsNot(lost, writer)
        self.assertEqual("7", writer.ask("GET", "number"))
        self._whole()
        self.assertEqual("7", lost.ask("GET", "number"))

    def test_only_a_replica_keeps_its_disk(self) -> None:
        lost = self._filled()
        kept, other = (item for item in self.cluster.instances if item is not lost)
        self.cluster.kill()
        lost.lose_disk()
        other.lose_disk()
        self.cluster.start()
        writer = self._writer(SWITCHED)
        self.assertIs(kept, writer, self.cluster.logs())
        self.assertEqual("7", writer.ask("GET", "number"))

    def test_the_writer_comes_back_empty_at_once(self) -> None:
        lost = self._filled()
        lost.kill()
        lost.lose_disk()
        lost.start()
        writer = self._writer(SWITCHED)
        self.assertEqual("7", writer.ask("GET", "number"))
        self._whole()
        self.assertEqual("7", lost.ask("GET", "number"))

    def test_empty_ones_wait_for_the_one_that_holds_the_data(self) -> None:
        writer = self._filled()
        self.cluster.kill()
        others = [item for item in self.cluster.instances if item is not writer]
        for item in others:
            item.lose_disk()
            item.start()
        within(QUIET, self.cluster.writers)
        self.assertEqual([], self.cluster.writers(), self.cluster.logs())
        writer.start()
        self.assertEqual("7", self._writer(SWITCHED).ask("GET", "number"))

    def test_the_sentinels_pick_no_instance_without_data(self) -> None:
        writer = self._filled()
        self.cluster.kill()
        for item in self.cluster.instances:
            if item is not writer:
                item.lose_data()
                item.start()
        within(2 * QUIET, self.cluster.writers)
        self.assertEqual([], self.cluster.writers(), self.cluster.logs())
        writer.start()
        self.assertEqual("7", self._writer(SWITCHED).ask("GET", "number"))

    def test_redis_never_starts_as_a_writer_by_itself(self) -> None:
        writer = self._filled()
        writer.kill()
        writer.start("redis")
        self.assertEqual("slave", within(QUIET, lambda: writer.field("role")))
        self.assertEqual("0", writer.field("slave_priority"))

    def test_all_disks_are_lost_and_redis_starts_empty(self) -> None:
        self._filled()
        self.cluster.kill()
        for item in self.cluster.instances:
            item.lose_disk()
        self.cluster.start()
        self.assertEqual("0", self._writer().ask("DBSIZE"))

    def test_the_writer_dies_and_comes_back_as_a_replica(self) -> None:
        dead = self._filled()
        dead.kill()
        others = [item for item in self.cluster.instances if item is not dead]
        writer = self._writer(SWITCHED, *others)
        self.assertEqual("OK", writer.ask("SET", "number", "8"))
        dead.start()
        self._whole()
        self.assertEqual("8", dead.ask("GET", "number"))
        self.assertEqual([writer], self.cluster.writers())

    def test_the_writer_hangs_and_wakes_up_as_a_replica(self) -> None:
        hanging = self._filled()
        hanging.signal(signal.SIGSTOP)
        others = [item for item in self.cluster.instances if item is not hanging]
        writer = self._writer(SWITCHED, *others)
        self.assertEqual("OK", writer.ask("SET", "number", "8"))
        hanging.signal(signal.SIGCONT)
        self.assertTrue(
            within(STARTED, lambda: hanging.ask("GET", "number") == "8"),
            self.cluster.logs(),
        )
        self.assertEqual([writer], self.cluster.writers())

    def test_an_old_writer_that_has_not_caught_up_is_never_picked(self) -> None:
        old = self._filled()
        client = old.connect()
        self.addCleanup(client.close)
        old.signal(signal.SIGSTOP)
        client.sendall(b"SET unseen " + b"x" * 60 + b"\n" + b"INCR many\n" * 5000)
        others = [item for item in self.cluster.instances if item is not old]
        writer = self._writer(SWITCHED, *others)
        self.assertEqual("OK", writer.ask("SET", "number", "8"))
        self.assertEqual("1", writer.ask("WAIT", "1", "3000"))
        old.signal(signal.SIGCONT)

        def follows() -> bool:
            return (
                old.field("role") == "slave" and old.field("master_link_status") != "up"
            )

        self.assertTrue(within(STARTED, follows), self.cluster.logs())
        writer.kill()
        (third,) = [item for item in others if item is not writer]
        self.assertIs(third, self._writer(SWITCHED, old, third), self.cluster.logs())
        self.assertEqual("8", third.ask("GET", "number"))
        self.assertTrue(within(STARTED, lambda: old.ask("GET", "number") == "8"))

    def test_an_old_writer_that_wakes_up_after_the_new_one_died_is_never_picked(
        self,
    ) -> None:
        old = self._filled()
        old.signal(signal.SIGSTOP)
        others = [item for item in self.cluster.instances if item is not old]
        writer = self._writer(SWITCHED, *others)
        self.assertEqual("OK", writer.ask("SET", "number", "8"))
        self.assertEqual("1", writer.ask("WAIT", "1", "3000"))
        writer.kill()
        time.sleep(LONG_AWAY)
        old.signal(signal.SIGCONT)
        (third,) = [item for item in others if item is not writer]
        self.assertIs(third, self._writer(WOKEN, old, third), self.cluster.logs())
        self.assertEqual("8", third.ask("GET", "number"))
        self.assertTrue(within(STARTED, lambda: old.ask("GET", "number") == "8"))

    def test_an_old_writer_opens_when_all_others_have_lost_their_data(self) -> None:
        old = self._filled()
        client = old.connect()
        self.addCleanup(client.close)
        old.signal(signal.SIGSTOP)
        client.sendall(b"INCR many\n" * 5000)
        others = [item for item in self.cluster.instances if item is not old]
        self._writer(SWITCHED, *others)
        for item in others:
            item.kill()
            item.lose_disk()
        old.signal(signal.SIGCONT)
        for item in others:
            item.start()
        self.assertIs(old, self._writer(SWITCHED), self.cluster.logs())
        self.assertEqual("7", old.ask("GET", "number"))

    def _written_without(self, away: Instance, writer: Instance) -> None:
        away.kill()
        (third,) = [
            item for item in self.cluster.instances if item not in (away, writer)
        ]
        time.sleep(QUIET)
        self.assertEqual("OK", writer.ask("SET", "number", "8"))
        self.assertEqual("1", writer.ask("WAIT", "1", "3000"))
        self.assertTrue(within(STARTED, lambda: third.ask("GET", "number") == "8"))
        time.sleep(QUIET)

    def test_one_that_was_away_is_not_picked_over_the_one_that_stayed(self) -> None:
        writer = self._filled()
        away, stayed = (item for item in self.cluster.instances if item is not writer)
        self._written_without(away, writer)
        writer.kill()
        time.sleep(LONG_AWAY)
        away.start()
        self.assertIs(stayed, self._writer(SWITCHED, away, stayed), self.cluster.logs())
        self.assertEqual("8", stayed.ask("GET", "number"))
        self.assertTrue(within(STARTED, lambda: away.ask("GET", "number") == "8"))

    def test_the_newest_data_wins_when_all_stop_and_the_writer_is_lost(self) -> None:
        writer = self._filled()
        away, stayed = (item for item in self.cluster.instances if item is not writer)
        self._written_without(away, writer)
        self.cluster.kill()
        away.start()
        time.sleep(QUIET)
        stayed.start()
        self.assertIs(stayed, self._writer(SWITCHED, away, stayed), self.cluster.logs())
        self.assertEqual("8", stayed.ask("GET", "number"))

    def test_a_writer_that_ends_hands_over_first(self) -> None:
        leaving = self._filled()
        self.assertEqual(0, leaving.run("leave.sh"))
        self.assertEqual("slave", leaving.field("role"), self.cluster.logs())
        writer = self._writer(10)
        self.assertIsNot(leaving, writer)
        self.assertEqual("7", writer.ask("GET", "number"))

    def test_a_writer_without_a_replica_does_not_wait_for_one(self) -> None:
        leaving = self._filled()
        for item in self.cluster.instances:
            if item is not leaving:
                item.kill()
        since = time.monotonic()
        self.assertEqual(0, leaving.run("leave.sh"))
        self.assertLess(time.monotonic() - since, 10)
        self.assertEqual("master", leaving.field("role"))


if __name__ == "__main__":
    unittest.main()
