"""Run the planned handover of the role against real Redis and Sentinel processes."""

import unittest
from pathlib import Path

from . import _play

CONTAINER = Path(__file__).with_name("fixtures") / "container.sh"


class TestHandover(_play.PlayCase, unittest.TestCase):
    """`a` leads, `c` is away and `b` lost its disk, so only `b` can take the lead."""

    def setUp(self):
        super().setUp()
        self.install()
        self.fill()
        for host in _play.real.HOSTS:
            self.cluster.sentinel(host, "DEBUG", "info-period", "10000")
        self.cluster.kill("c", "redis")
        self.calls = self.cluster.base / "failover.log"
        self.calls.touch()

    def hand_over(self):
        """Returns: the running handover away from `a`, during which `b` is busy for a moment."""
        leader = self.cluster.name("a", "redis")
        return self.play(
            "utils/handover.yml",
            CONTAINER,
            [{"service": leader, "host_id": "a"}],
            {
                **self.cluster.sentinel_environment("a"),
                "BUSY_PID": str(self.cluster.processes["redis", "b"].pid),
                "CALLS": str(self.calls),
            },
            handover_primary=leader,
            DB_HA_ROLL_PRIMARY_NODE="localhost",
        )

    def test_the_lead_goes_to_a_replica_only_once_its_copy_is_complete(self):
        self.cluster.redis("a", "CONFIG", "SET", "repl-diskless-sync-delay", "600")
        self.restart_empty("b")
        self.assertTrue(_play.real.wait_for(lambda: self.cluster.partial() == ["b"]))
        self.assertTrue(
            _play.real.wait_for(lambda: self.cluster.redis("b", "PING") == "PONG")
        )
        run = self.hand_over()
        self.assertTrue(
            _play.real.wait_for(lambda: self.calls.stat().st_size), self.played()
        )
        self.cluster.redis("a", "CONFIG", "SET", "repl-diskless-sync-delay", "0")
        self.assertEqual(run.wait(90), 0, self.played())
        self.assert_recovers("a", "b", without=["a"])


if __name__ == "__main__":
    unittest.main()
