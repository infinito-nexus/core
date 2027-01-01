"""Forget a lost node with the task file of the role, against real Redis and Sentinel processes."""

import os
import shlex
import unittest
from pathlib import Path

from . import _play

CONTAINER = Path(__file__).with_name("fixtures") / "containers.sh"
NEW_HOST = "d"
PLAY_S = 300


class TestForget(_play.PlayCase, unittest.TestCase):
    """The inventory lists `d` in the place of the lost host, and nothing runs there yet."""

    def setUp(self):
        super().setUp()
        self.install()
        self.fill()
        self.containers = self.cluster.base / "containers"
        self.containers.mkdir()
        self.calls = self.cluster.base / "calls"
        self.calls.touch()

    def forget(self, *hosts, stopped=()):
        """Returns: the running play, with these hosts and the new one in the inventory.

        Args:
            hosts: hosts that stay.
            stopped: hosts whose Sentinel ends although its container is there.
        """
        for (kind, host), environment in self.cluster.environments.items():
            name = (
                f"{_play.real.MASTER_NAME}-sentinel-{host}"
                if kind == "sentinel"
                else self.cluster.name(host, kind)
            )
            (self.containers / f"cid-{name}").write_text(
                "".join(
                    f"export {key}={shlex.quote(value)}\n"
                    for key, value in environment.items()
                    if os.environ.get(key) != value
                ),
                encoding="utf-8",
            )
        for host in stopped:
            self.cluster.kill(host, "sentinel")
        instances = [(host, self.cluster.name(host, "redis")) for host in hosts]
        return self.play(
            "utils/forget.yml",
            CONTAINER,
            [
                {"service": service, "host_id": host, "host": "localhost"}
                for host, service in [*instances, (NEW_HOST, f"redis-{NEW_HOST}")]
            ],
            {
                **os.environ,
                "CALLS": str(self.calls),
                "CONTAINERS": str(self.containers),
                "PATH": f"{self.cluster.bin}:{os.environ['PATH']}",
            },
        )

    def called(self, *words):
        """Returns: the hosts whose Sentinel got this command from the step, in order."""
        log = self.calls.read_text(encoding="utf-8")  # nocheck: cache-read  a live log
        calls = [line.split() for line in log.splitlines()]
        return [name.split("-")[-1] for name, *call in calls if call == list(words)]

    def assert_forgets(self, *hosts, **options):
        self.assertEqual(self.forget(*hosts, **options).wait(PLAY_S), 0, self.played())

    def assert_stops(self, *hosts, names, **options):
        """The play stops with a message that names the Redis of these hosts as the masters."""
        self.assertNotEqual(
            self.forget(*hosts, **options).wait(PLAY_S), 0, self.played()
        )
        masters = " and ".join(self.cluster.name(host, "redis") for host in names)
        self.assertIn(f"The Sentinels name {masters} as", self.played())

    def assert_refuses(self, *hosts, names, **options):
        """The play stops, and every Sentinel still knows both replicas."""
        self.assert_stops(*hosts, names=names, **options)
        self.assertEqual(
            {self.cluster.known(host)[0] for _, host in self._sentinels()}, {"2"}
        )

    def _sentinels(self):
        return [key for key in self.cluster.processes if key[0] == "sentinel"]

    def hold_back(self, *hosts):
        """No Sentinel promotes one of these replicas until `let_lead`."""
        candidates = {len(self._replicas()) - len(hosts)}
        for host in hosts:
            self.cluster.redis(host, "CONFIG", "SET", "replica-priority", "0")
        self.assertTrue(
            _play.real.wait_for(
                lambda: (
                    {self.cluster.candidates(h) for _, h in self._sentinels()}
                    == candidates
                )
            )
        )

    def _replicas(self):
        return [h for h in _play.real.HOSTS if h not in self.cluster.masters()]

    def let_lead(self, *hosts):
        for host in hosts:
            self.cluster.redis(host, "CONFIG", "SET", "replica-priority", "100")

    def test_the_sentinels_keep_their_memory_while_their_master_waits_without_data(
        self,
    ):
        self.hold_back("b", "c")
        self.restart_empty("a")
        self.assert_waits("a")
        self.assert_refuses("a", "b", "c", names=["a"])
        self.let_lead("b", "c")
        self.assert_recovers("a", "b", "c", without=["a"])

    def test_an_empty_master_founds_no_new_cluster_while_the_others_are_down(self):
        for host in ("b", "c"):
            self.cluster.kill(host, "redis")
        self.restart_empty("a")
        self.assert_waits("a")
        self.assert_refuses("a", "b", "c", names=["a"])
        for host in ("b", "c"):
            self.cluster.start_redis(host)
        self.assert_recovers("a", "b", "c", without=["a"])

    def test_a_lost_master_stays_known_until_a_replica_has_taken_over(self):
        self.hold_back("b", "c")
        self.lose_host("a")
        self.assert_refuses("b", "c", names=["a"])
        self.let_lead("b", "c")
        self.assert_recovers("b", "c")

    def test_a_master_with_an_unfinished_copy_is_no_master_to_start_from(self):
        (self.cluster.volume("a", "redis") / _play.real.PARTIAL).touch()
        self.assert_refuses("a", "b", "c", names=["a"])

    def test_sentinels_that_name_two_masters_keep_their_memory(self):
        name, port = _play.real.MASTER_NAME, str(self.cluster.port)
        self.cluster.sentinel("c", "REMOVE", name)
        self.cluster.sentinel(
            "c", "MONITOR", name, self.cluster.name("b", "redis"), port, "2"
        )
        self.assert_stops("a", "b", "c", names=["a", "b"])
        self.assertEqual(self.cluster.known("a"), ("2", "2"))

    def test_a_sentinel_that_gives_no_answer_stops_the_step(self):
        self.assertNotEqual(
            self.forget("a", "b", "c", stopped=["c"]).wait(PLAY_S), 0, self.played()
        )
        self.assertIn(
            f"name {self.cluster.name('a', 'redis')} and no master as", self.played()
        )
        self.assertEqual({self.cluster.known(host)[0] for host in ("a", "b")}, {"2"})

    def test_a_lost_node_leaves_the_memory_of_every_sentinel(self):
        self.lose_host("a")
        self.assert_recovers("b", "c")
        self.assert_forgets("b", "c")
        self.assertEqual(
            {self.cluster.known(host) for host in ("b", "c")}, {("1", "1")}
        )
        self.assert_recovers("b", "c")

    def test_a_host_without_a_running_sentinel_has_nothing_to_forget(self):
        for host in _play.real.HOSTS:
            self.cluster.kill(host, "sentinel")
        self.assert_forgets("a", "b", "c")

    def assert_the_second_waits(self, recover):
        """The step asks the first Sentinel again and again, and resets the second one only once the first is back.

        Args:
            recover: gives the first Sentinel back what it needs.
        """
        run = self.forget("a", "b")
        self.assertTrue(
            _play.real.wait_for(
                lambda: (
                    len(self.called("MASTER", _play.real.MASTER_NAME)) > 2
                    or run.poll() is not None
                ),
                PLAY_S,
            ),
            self.played(),
        )
        self.assertEqual(self.called("RESET", "*"), ["a"], self.played())
        recover()
        self.assertEqual(run.wait(PLAY_S), 0, self.played())
        self.assertEqual(self.called("RESET", "*"), ["a", "b"])
        self.assertEqual(
            {self.cluster.known(host) for host in ("a", "b")}, {("1", "1")}
        )

    def test_the_next_sentinel_waits_until_the_one_before_knows_the_replicas(self):
        self.lose_host("c")
        self.cluster.redis("a", "ACL", "SETUSER", "sentinel", "-info")
        self.assert_the_second_waits(
            lambda: self.cluster.redis("a", "ACL", "SETUSER", "sentinel", "+info")
        )

    def test_the_next_sentinel_waits_until_the_one_before_knows_the_others(self):
        self.lose_host("c")
        self.cluster.sentinel("b", "DEBUG", "publish-period", "600000")
        self.assert_the_second_waits(
            lambda: self.cluster.sentinel("b", "DEBUG", "publish-period", "500")
        )

    def test_a_change_of_the_master_in_between_stops_the_step(self):
        self.lose_host("c")
        self.cluster.redis("a", "ACL", "SETUSER", "sentinel", "-info")
        run = self.forget("a", "b")
        self.assertTrue(
            _play.real.wait_for(lambda: "0" in self.cluster.known("a"), PLAY_S),
            self.played(),
        )
        self.assertEqual(
            self.cluster.sentinel("b", "FAILOVER", _play.real.MASTER_NAME), "OK"
        )
        self.assertNotEqual(run.wait(PLAY_S), 0, self.played())
        self.assertEqual(self.called("RESET", "*"), ["a"], self.played())
        self.assertEqual(self.cluster.named("a"), "b")
        self.assertEqual(self.cluster.known("a"), ("1", "1"))
        self.assertEqual(self.cluster.known("b"), ("2", "2"))


if __name__ == "__main__":
    unittest.main()
