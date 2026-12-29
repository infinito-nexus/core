"""Rotate the passwords with the task files of the role, against real Redis and Sentinel processes."""

import os
import secrets
import shlex
import unittest
from pathlib import Path

from . import _play

CONTAINER = Path(__file__).with_name("fixtures") / "containers.sh"
PLAY_S = 120
SECRETS = ("REDIS", "REDIS_SENTINEL", "REDIS_HAPROXY_CHECK", "REDIS_REPLICA")


class TestRotation(_play.PlayCase, unittest.TestCase):
    """`a` leads, `b` and `c` follow."""

    def setUp(self):
        super().setUp()
        self.install()
        self.fill()
        self.containers = self.cluster.base / "containers"
        self.containers.mkdir()
        self.calls = self.cluster.base / "calls"
        self.calls.touch()
        self.rotated = {f"{name}_PASSWORD": secrets.token_hex(8) for name in SECRETS}

    def run_tasks(self, tasks_from, **variables):
        """Returns: the running play, which finds the container of every process that runs now."""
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
        return self.play(
            tasks_from,
            CONTAINER,
            [
                {
                    "service": self.cluster.name(host, "redis"),
                    "host_id": host,
                    "host": "localhost",
                }
                for host in _play.real.HOSTS
            ],
            {
                **os.environ,
                "CALLS": str(self.calls),
                "CONTAINERS": str(self.containers),
                "PATH": f"{self.cluster.bin}:{os.environ['PATH']}",
            },
            MASK_CREDENTIALS_IN_LOGS=True,
            **variables,
        )

    def accept(self):
        run = self.run_tasks("utils/rotation/accept.yml", **self.rotated)
        self.assertEqual(run.wait(PLAY_S), 0, self.played())

    def roll(self, host):
        """The instance restarts with the rotated passwords, like a member of the roll."""
        self.cluster.password = self.rotated["REDIS_PASSWORD"]
        self.cluster.replica_password = self.rotated["REDIS_REPLICA_PASSWORD"]
        self.restart(host)

    def follows(self, host):
        return self.cluster.info(host).get("master_link_status") == "up"

    def test_a_rolled_replica_follows_the_master_that_still_has_the_old_passwords(
        self,
    ):
        self.accept()
        self.roll("b")
        self.assertTrue(
            _play.real.wait_for(lambda: self.follows("b")), self.cluster.info("b")
        )

    def test_an_instance_that_does_not_run_stops_nothing(self):
        self.cluster.kill("c", "redis")
        self.accept()

    def test_the_lead_moves_only_once_the_rolled_replicas_follow(self):
        leader = self.cluster.name("a", "redis")
        for host in ("b", "c"):
            self.cluster.redis(host, "CONFIG", "SET", "masterauth", "wrong")
        self.cluster.redis("a", "CLIENT", "KILL", "TYPE", "replica")
        self.assertTrue(
            _play.real.wait_for(lambda: not self.follows("b") and not self.follows("c"))
        )
        run = self.run_tasks(
            "utils/handover.yml",
            handover_primary=leader,
            DB_HA_ROLL_PRIMARY_NODE="localhost",
        )
        self.assertTrue(
            _play.real.wait_for(lambda: self.asked(leader) > 1), self.played()
        )
        self.assertEqual(self.cluster.named("a"), "a")
        for host in ("b", "c"):
            self.cluster.redis(
                host, "CONFIG", "SET", "masterauth", self.cluster.replica_password
            )
        self.assertEqual(run.wait(PLAY_S), 0, self.played())
        self.assert_recovers("a", "b", "c", without=["a"])

    def asked(self, leader):
        """Returns: how often the handover asked a replica for its link."""
        log = self.calls.read_text(encoding="utf-8")  # nocheck: cache-read  a live log
        return sum(
            line.endswith("INFO replication") and f"cid-{leader} " not in line
            for line in log.splitlines()
        )


if __name__ == "__main__":
    unittest.main()
