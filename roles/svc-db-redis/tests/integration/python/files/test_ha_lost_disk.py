"""Run three real Redis instances and three real Sentinels through the start-up
wrappers of the role and take disks, Sentinels and hosts away from them."""

import os
import shutil
import subprocess
import time
import unittest

from ._cluster import (
    BEHIND,
    FIXTURES,
    HOSTS,
    KEYS,
    MASTER_NAME,
    PARTIAL,
    ROLE,
    WAITING,
    ClusterCase,
    wait_for,
)

PROBE = ROLE / "files" / "shell" / "primary_probe.sh"
RESOLVE_CONTAINER = FIXTURES.parent / "logging_resolve_container_id_stub.sh"


class TestFirstInstall(ClusterCase, unittest.TestCase):
    def test_three_empty_instances_end_with_the_founder_as_master(self):
        self.install()
        self.assertEqual(self.cluster.masters(), ["a"])

    def test_the_founder_starts_once_the_last_sentinel_answers(self):
        for host in HOSTS:
            self.cluster.start_redis(host)
        for host in ("a", "b"):
            self.cluster.start_sentinel(host)
        self.assert_waits("a")
        self.assertEqual(self.cluster.masters(), [])
        self.assertEqual([self.probe(host) for host in HOSTS], [4, 4, 2])
        self.cluster.start_sentinel("c")
        self.assertTrue(wait_for(self.cluster.settled))
        self.assertEqual(self.cluster.masters(), ["a"])
        self.assertEqual([self.probe(host) for host in HOSTS], [0, 1, 1])

    def probe(self, host):
        """Returns: the exit code of the primary probe, which runs in place of the Sentinel container of the host."""
        for name, source in (
            ("primary-probe-redis", PROBE),
            ("resolve-container-id", RESOLVE_CONTAINER),
            ("container", FIXTURES / "container_here.sh"),
        ):
            shutil.copy(source, self.cluster.bin / name)
        return subprocess.run(
            [
                "bash",
                str(self.cluster.bin / "primary-probe-redis"),
                MASTER_NAME,
                self.cluster.name(host, "redis"),
            ],
            env={**self.cluster.sentinel_environment(host), "RESOLVE_LOG": os.devnull},
            check=False,
        ).returncode


class TestFirstCopy(ClusterCase, unittest.TestCase):
    """`a` holds the only data, as after a migration, when `b` and `c` join it and cannot finish their first copy."""

    def setUp(self):
        super().setUp()
        self.cluster.copy_delay_s = 600
        for host in HOSTS:
            self.cluster.start_sentinel(host)
        self.cluster.start_redis("a")
        self.assertTrue(wait_for(lambda: self.cluster.masters() == ["a"]))
        self.cluster.redis("a", "CONFIG", "SET", "min-replicas-to-write", "0")
        self.cluster.fill("a", KEYS)
        for host in ("b", "c"):
            self.cluster.start_redis(host)
        self.assertTrue(
            wait_for(lambda: {self.cluster.known(h)[0] for h in HOSTS} == {"2"})
        )
        self.cluster.copy_delay_s = 0

    def let_them_copy(self):
        self.cluster.redis("a", "CONFIG", "SET", "repl-diskless-sync-delay", "0")
        self.assertTrue(wait_for(self.cluster.settled))

    def restart_all_with_the_master_last(self):
        for host in HOSTS:
            self.cluster.kill(host, "redis")
        for host in ("b", "c"):
            self.cluster.start_redis(host)
        self.assert_waits("b", "c")
        self.cluster.start_redis("a")
        self.assert_recovers(*HOSTS)

    def test_no_unfinished_replica_takes_the_lead(self):
        self.cluster.kill("a", "redis")
        self.wait_for_a_refused_failover()
        self.assertEqual(self.cluster.masters(), [])
        self.cluster.start_redis("a")
        self.assert_recovers(*HOSTS)

    def test_unfinished_replicas_wait_for_their_master_after_a_restart(self):
        self.restart_all_with_the_master_last()

    def test_a_copy_that_is_not_on_the_disk_yet_is_unfinished(self):
        for host in ("b", "c"):
            self.cluster.redis(host, "CONFIG", "SET", "rdb-key-save-delay", "200000")
        self.let_them_copy()
        self.assertFalse(
            wait_for(lambda: self.cluster.partial() != ["b", "c"], 3),
            "a mark is gone although the copy is not in the append-only files yet",
        )
        self.restart_all_with_the_master_last()

    def test_a_marked_volume_with_a_whole_copy_leads_once_the_mark_is_removed(self):
        for host in ("b", "c"):
            self.cluster.redis(host, "CONFIG", "SET", "rdb-key-save-delay", "20000")
        self.let_them_copy()
        self.cluster.kill("a", "redis")
        self.wait_for_a_refused_failover()
        self.assertTrue(wait_for(lambda: self.base_file_size("b") > 1000))
        self.cluster.redis("b", "PING")
        self.assertEqual(self.cluster.partial(), ["b", "c"])
        self.cluster.kill("b", "redis")
        (self.cluster.volume("b", "redis") / PARTIAL).unlink()
        self.cluster.start_redis("b")
        self.assertTrue(wait_for(lambda: self.cluster.masters() == ["b"]))
        self.assertTrue(self.all_hold_the_keys("b"))

    def base_file_size(self, host):
        files = self.cluster.volume(host, "redis").glob("appendonlydir/*.base.rdb")
        return max(path.stat().st_size for path in files)

    def test_an_unfinished_volume_is_marked_until_its_copy_is_complete(self):
        self.assertEqual(
            self.cluster.partial(),
            ["b", "c"],
            f"an unfinished copy has no {PARTIAL}",
        )
        self.let_them_copy()
        self.assertTrue(wait_for(lambda: self.cluster.partial() == []))

    def test_a_replica_that_became_the_master_loses_its_mark(self):
        for host in HOSTS:
            self.cluster.kill(host, "sentinel")
        self.cluster.redis("b", "REPLICAOF", "NO", "ONE")
        self.assertTrue(wait_for(lambda: self.cluster.partial() == ["c"], 15))

    def test_a_finished_replica_can_lead_also_after_a_restart(self):
        self.cluster.redis("b", "CONFIG", "REWRITE")
        self.let_them_copy()
        self.assertTrue(wait_for(lambda: self.cluster.partial() == []))
        self.restart("b")
        self.assertTrue(wait_for(self.cluster.settled))
        for host in ("a", "c"):
            self.cluster.kill(host, "redis")
        self.assertTrue(wait_for(lambda: self.cluster.masters() == ["b"]))
        self.assertTrue(self.all_hold_the_keys("b"))


class TestLostDisk(ClusterCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.install()
        self.master = self.fill()

    def test_a_master_that_lost_its_disk_comes_back_as_replica_with_the_data(self):
        self.restart_empty(self.master)
        self.assert_recovers(*HOSTS, without=[self.master])
        self.assertIn(WAITING, self.cluster.log(self.master, "redis"))

    def test_a_replica_that_lost_its_disk_is_filled_again_without_waiting(self):
        self.restart_empty("b")
        self.assert_recovers(*HOSTS, without=["b"])
        self.assertNotIn(WAITING, self.cluster.log("b", "redis"))


class TestSilentSentinels(ClusterCase, unittest.TestCase):
    down_after_ms = 1000

    def setUp(self):
        super().setUp()
        self.install()
        self.fill()

    def lose_the_master_disk_in_silence(self, master):
        for host in HOSTS:
            self.cluster.kill(host, "sentinel")
        self.restart_empty(master)
        self.assert_waits(master)

    def end_the_silence(self):
        for host in HOSTS:
            self.cluster.start_sentinel(host)

    def test_the_founder_waits_and_follows_once_the_sentinels_are_back(self):
        self.lose_the_master_disk_in_silence("a")
        time.sleep(3)
        self.assertEqual(self.cluster.masters(), [])
        self.assertTrue(self.all_hold_the_keys("b", "c"))
        self.assertEqual(
            list(self.cluster.volume("a", "redis").iterdir()),
            [],
            "the deploy would take this volume for one that holds data",
        )
        self.end_the_silence()
        self.assert_recovers(*HOSTS, without=["a"])

    def test_a_later_master_does_not_follow_its_own_replica(self):
        self.cluster.sentinel("a", "FAILOVER", MASTER_NAME)
        self.assertTrue(
            wait_for(lambda: self.cluster.masters() != ["a"] and self.cluster.settled())
        )
        master = self.only_master()
        self.lose_the_master_disk_in_silence(master)
        self.end_the_silence()
        self.assert_recovers(*HOSTS, without=[master])

    def test_after_a_long_silence_a_restarted_replica_ends_the_wait(self):
        self.lose_the_master_disk_in_silence("a")
        time.sleep(self.cluster.down_after_ms / 100)
        self.end_the_silence()
        self.wait_for_a_refused_failover()
        self.restart("b")
        self.assert_recovers(*HOSTS, without=["a"])

    def test_sentinels_without_a_memory_do_not_make_the_empty_founder_a_master(self):
        self.lose_the_master_disk_in_silence("a")
        for host in HOSTS:
            self.cluster.lose_disk(host, "sentinel")
        self.end_the_silence()
        self.assertEqual({self.cluster.named(host) for host in HOSTS}, {"a"})
        time.sleep(6)
        self.assertEqual(self.cluster.masters(), [])
        self.assertTrue(self.all_hold_the_keys("b", "c"))
        self.give_the_lead_to("b")
        self.restart("c")
        self.assert_recovers(*HOSTS)
        self.assertEqual(self.cluster.masters(), ["b"])

    def give_the_lead_to(self, master):
        """The way of the README for Sentinels that lost their memory."""
        self.cluster.redis(master, "REPLICAOF", "NO", "ONE")
        name, port = self.cluster.name(master, "redis"), str(self.cluster.port)
        for host in HOSTS:
            self.cluster.sentinel(host, "REMOVE", MASTER_NAME)
            self.cluster.sentinel(host, "MONITOR", MASTER_NAME, name, port, "2")
        for host in HOSTS:
            self.cluster.kill(host, "sentinel")
            self.cluster.start_sentinel(host)


class TestAllHostsAreBack(ClusterCase, unittest.TestCase):
    down_after_ms = 1000

    def setUp(self):
        super().setUp()
        self.install()
        self.old = self.fill()
        others = [host for host in HOSTS if host != self.old]
        self.lose_host(self.old)
        self.assertTrue(wait_for(lambda: self.cluster.settled(*others)))
        self.new = self.only_master()
        self.assert_watched(self.new, *others)
        self.third = next(host for host in others if host != self.new)
        self.cluster.redis(self.new, "SET", "late", "yes")
        self.assertTrue(wait_for(lambda: self.late(self.third)))
        for host in others:
            self.lose_host(host)

    def late(self, host):
        return self.cluster.redis(host, "GET", "late") == "yes"

    def start_host(self, host):
        self.cluster.start_redis(host)
        self.assertTrue(self.cluster.start_sentinel(host))

    def assert_the_late_write_survives(self, *order):
        for host in order:
            self.start_host(host)
        self.assertTrue(
            wait_for(
                lambda: (
                    self.cluster.settled() and all(self.late(host) for host in HOSTS)
                )
            ),
            {host: (self.cluster.info(host), self.late(host)) for host in HOSTS},
        )

    def test_an_old_master_that_is_back_first_does_not_lead_the_new_one(self):
        self.assert_the_late_write_survives(self.old, self.new, self.third)

    def test_an_old_master_that_is_back_first_does_not_lead_a_replica(self):
        self.assert_the_late_write_survives(self.old, self.third, self.new)

    def start_the_old_master_alone(self):
        """Two hosts are back with their Sentinels, and only the old master runs."""
        for host in (self.third, self.old):
            self.assertTrue(self.cluster.start_sentinel(host))
        self.assertTrue(wait_for(lambda: self.cluster.named(self.old) == self.new))
        self.cluster.start_redis(self.old)
        self.assertTrue(wait_for(lambda: self.cluster.info(self.old)))
        before = self.refused_failovers()
        self.assertTrue(
            wait_for(
                lambda: self.cluster.masters() or self.refused_failovers() > before + 2
            )
        )
        self.assertEqual(self.cluster.masters(), [])

    def refused_failovers(self):
        return sum(
            self.cluster.log(host, "sentinel").count("-failover-abort-no-good-slave")
            for host in (self.old, self.third)
        )

    def test_an_old_master_waits_for_the_replica_that_holds_the_later_writes(self):
        self.start_the_old_master_alone()
        self.cluster.start_redis(self.third)
        self.assertTrue(
            wait_for(
                lambda: (
                    self.cluster.settled(self.old, self.third) and self.late(self.old)
                )
            )
        )
        self.assertEqual(self.cluster.masters(), [self.third])
        self.assertTrue(wait_for(lambda: not self.cluster.is_behind(self.old)))
        self.assert_the_late_write_survives(self.new)

    def test_an_old_master_leads_when_the_operator_gives_the_later_writes_up(self):
        self.start_the_old_master_alone()
        (self.cluster.volume(self.old, "redis") / BEHIND).unlink()
        self.assertTrue(wait_for(lambda: self.cluster.masters() == [self.old]))
        self.assertTrue(wait_for(lambda: self.cluster.named(self.third) == self.old))
        self.restart(self.old)
        self.assertTrue(
            wait_for(
                lambda: (
                    self.cluster.masters() == [self.old]
                    and not self.cluster.is_behind(self.old)
                )
            )
        )


class TestSentinelsMadeToForget(ClusterCase, unittest.TestCase):
    """The steps of 'The Sentinels forgot the replicas' in the README while one host is away."""

    down_after_ms = 1000

    def setUp(self):
        super().setUp()
        self.install()
        first = self.fill()
        self.lose_host(first)
        self.assertTrue(
            wait_for(lambda: self.cluster.settled(*(h for h in HOSTS if h != first)))
        )
        self.assertTrue(self.cluster.start_sentinel(first))
        self.cluster.start_redis(first)
        self.assert_recovers(*HOSTS)
        self.assertTrue(wait_for(self.agreed_on_the_master))
        self.away = self.only_master()
        self.lose_host(self.away)
        self.rest = [host for host in HOSTS if host != self.away]
        self.assert_recovers(*self.rest)

    def agreed_on_the_master(self):
        masters = self.cluster.masters()
        return len(masters) == 1 and all(
            [self.cluster.watched(host)] == masters for host in HOSTS
        )

    def monitor_anew(self, chosen):
        for host in self.rest:
            self.assertEqual(self.cluster.sentinel(host, "REMOVE", MASTER_NAME), "OK")
            self.assertEqual(
                self.cluster.sentinel(
                    host,
                    "MONITOR",
                    MASTER_NAME,
                    self.cluster.name(chosen, "redis"),
                    str(self.cluster.port),
                    "2",
                ),
                "OK",
            )
        for host in self.rest:
            self.cluster.kill(host, "sentinel")
            self.assertTrue(self.cluster.start_sentinel(host))

    def test_the_host_that_was_away_does_not_bring_its_old_data_back(self):
        chosen = self.only_master()
        self.monitor_anew(chosen)
        other = next(host for host in self.rest if host != chosen)
        self.restart(other)
        self.assertTrue(
            wait_for(
                lambda: self.cluster.sentinel(chosen, "FAILOVER", MASTER_NAME) == "OK"
            )
        )
        self.assertTrue(wait_for(lambda: self.cluster.masters() == [other]))
        self.assert_recovers(*self.rest)
        self.assertTrue(
            wait_for(
                lambda: all(self.cluster.watched(host) == other for host in self.rest)
            )
        )
        self.cluster.redis(other, "SET", "late", "yes")
        self.assertTrue(self.cluster.start_sentinel(self.away))
        self.cluster.start_redis(self.away)
        self.assertTrue(
            wait_for(
                lambda: (
                    self.cluster.settled()
                    and {self.cluster.redis(h, "GET", "late") for h in HOSTS} == {"yes"}
                )
            ),
            {host: self.cluster.info(host) for host in HOSTS},
        )


class TestLostHost(ClusterCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.install()
        self.master = self.fill()

    def assert_only_c_takes_the_lead(self):
        self.assert_waits("a", "b")
        time.sleep(5)
        self.assertEqual(self.cluster.masters(), [])
        self.cluster.start_sentinel("c")
        self.cluster.start_redis("c")
        self.assert_recovers(*HOSTS)
        self.assertEqual(self.cluster.masters(), ["c"])

    def test_a_master_that_lost_its_disk_leaves_the_lead_to_the_last_replica(self):
        self.lose_host("c")
        self.restart_empty(self.master)
        self.assert_recovers("a", "b", without=[self.master])

    def test_a_host_replaced_by_an_empty_one_does_not_lead(self):
        self.lose_host(self.master)
        self.replace_host(self.master)
        self.assert_recovers(*HOSTS, without=[self.master])

    def test_two_replaced_hosts_wait_for_the_one_that_holds_the_data(self):
        for host in HOSTS:
            self.lose_host(host)
        for host in ("a", "b"):
            self.replace_host(host)
        self.assert_only_c_takes_the_lead()

    def test_two_lost_disks_wait_for_the_host_that_holds_the_data(self):
        self.lose_host("c")
        for host in ("a", "b"):
            self.cluster.kill(host, "redis")
        for host in ("a", "b"):
            self.cluster.lose_disk(host, "redis")
            self.cluster.start_redis(host)
        self.assert_only_c_takes_the_lead()

    def test_a_replaced_host_finds_the_live_master_while_the_dead_one_stays_away(self):
        self.lose_host("a")
        self.assert_recovers("b", "c")
        master = self.only_master()
        self.assert_watched(master, "b", "c")
        replica = "c" if master == "b" else "b"
        self.lose_host(replica)
        self.replace_host(replica)
        self.assert_recovers("b", "c", without=[replica])


if __name__ == "__main__":
    unittest.main()
