"""Run the Redis Sentinel start-up wrapper against stub redis-cli/redis-server
binaries and check the Sentinel config it hands to redis-server."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT / "roles" / "svc-db-redis" / "files" / "shell" / "sentinel_start.sh"
)
FIXTURES = Path(__file__).with_name("fixtures")
STUBS = {
    "redis-cli": FIXTURES / "redis" / "cli_stub.sh",
    "redis-server": FIXTURES / "redis" / "server_stub.sh",
}


def _read(path):
    return path.read_text(
        encoding="utf-8"
    )  # nocheck: cache-read  tempdir file the script under test rewrites


class SentinelStartTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        (self.base / "answers").mkdir()
        for name, fixture in STUBS.items():
            shutil.copy(fixture, self.bin / name)
        self.password = self.base / "pw"
        self.password.write_text("secret\n", encoding="utf-8")
        self.conf = self.base / "sentinel.conf"

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self):
        env = os.environ.copy()
        env.update(
            {
                "PATH": f"{self.bin}:{env['PATH']}",
                "FAKE_DIR": str(self.base),
                "STUB_EXPECTED_AUTH": "secret",
                "SENTINEL_SELF": "redis-sentinel-a",
                "SENTINEL_PEERS": "redis-sentinel-b redis-sentinel-c",
                "SENTINEL_INSTANCES": "redis-a redis-b redis-c",
                "SENTINEL_MASTER_NAME": "redis",
                "SENTINEL_BOOTSTRAP": "redis-a",
                "SENTINEL_AUTH_USER": "sentinel",
                "SENTINEL_PASSWORD_FILE": str(self.password),
                "SENTINEL_CONF": str(self.conf),
                "SENTINEL_QUORUM": "2",
                "SENTINEL_DOWN_AFTER_MS": "5000",
                "SENTINEL_FAILOVER_MS": "10000",
                "SENTINEL_PARALLEL_SYNCS": "1",
                "SENTINEL_PORT": "26379",
                "REDIS_PORT": "6379",
                "SENTINEL_PEER_WAIT_S": "0",
            }
        )
        subprocess.run(["sh", str(SCRIPT)], env=env, check=True)
        argv = _read(self.base / "argv").split("\n")[:-1]
        self.assertEqual(argv, [str(self.conf), "--sentinel"])
        return _read(self.conf).splitlines()

    def test_fresh_sentinel_monitors_the_bootstrap_instance(self):
        lines = self._run()
        self.assertIn("sentinel monitor redis redis-a 6379 2", lines)
        for expected in (
            "sentinel resolve-hostnames yes",
            "sentinel announce-hostnames yes",
            "sentinel announce-ip redis-sentinel-a",
            "sentinel auth-user redis sentinel",
            "sentinel auth-pass redis secret",
            "requirepass secret",
            "sentinel down-after-milliseconds redis 5000",
            "sentinel failover-timeout redis 10000",
            "sentinel parallel-syncs redis 1",
        ):
            self.assertIn(expected, lines)

    def _peer_says(self, peer, master, epoch=0):
        """Args:
        peer: the other Sentinel that answers.
        master: the instance it names.
        epoch: the number of the failover that made it the master.
        """
        answers = self.base / "answers"
        (answers / peer).write_text(f"{master}\n6379\n", encoding="utf-8")
        (answers / f"{peer}.MASTER").write_text(
            f"name\nredis\nip\n{master}\nport\n6379\nconfig-epoch\n{epoch}\n",
            encoding="utf-8",
        )

    def _remember(self, master, epoch):
        self.conf.write_text(
            f"sentinel monitor redis {master} 6379 2\n"
            f"sentinel config-epoch redis {epoch}\n",
            encoding="utf-8",
        )

    def test_fresh_sentinel_follows_the_master_its_peers_report(self):
        self._peer_says("redis-sentinel-b", "redis-c", epoch=3)
        lines = self._run()
        self.assertIn("sentinel monitor redis redis-c 6379 2", lines)
        self.assertIn("sentinel config-epoch redis 3", lines)

    def test_a_peer_that_missed_the_last_failover_does_not_decide(self):
        self._remember("redis-c", 2)
        for peer in ("redis-sentinel-b", "redis-sentinel-c"):
            self._peer_says(peer, "redis-a", epoch=1)
        lines = self._run()
        self.assertIn("sentinel monitor redis redis-c 6379 2", lines)
        self.assertIn("sentinel config-epoch redis 2", lines)

    def test_the_peer_that_saw_the_last_failover_decides(self):
        self._remember("redis-a", 1)
        self._peer_says("redis-sentinel-b", "redis-a", epoch=1)
        self._peer_says("redis-sentinel-c", "redis-c", epoch=2)
        lines = self._run()
        self.assertIn("sentinel monitor redis redis-c 6379 2", lines)
        self.assertEqual(
            [line for line in lines if line.startswith("sentinel config-epoch")],
            ["sentinel config-epoch redis 2"],
        )

    def test_rewritten_state_survives_and_owned_lines_are_refreshed(self):
        self.conf.write_text(
            "sentinel monitor redis redis-b 6379 3\n"
            "sentinel auth-pass redis old\n"
            "sentinel myid abc\n"
            "sentinel config-epoch redis 4\n"
            "sentinel known-replica redis redis-a 6379\n",
            encoding="utf-8",
        )
        lines = self._run()
        self.assertIn("sentinel monitor redis redis-b 6379 2", lines)
        self.assertIn("sentinel auth-pass redis secret", lines)
        self.assertNotIn("sentinel auth-pass redis old", lines)
        self.assertIn("sentinel myid abc", lines)
        self.assertIn("sentinel config-epoch redis 4", lines)
        self.assertIn("sentinel known-replica redis redis-a 6379", lines)
        self.assertLess(
            lines.index("sentinel monitor redis redis-b 6379 2"),
            lines.index("sentinel config-epoch redis 4"),
        )

    def test_restarted_sentinel_follows_its_peers_over_a_stale_saved_master(self):
        self.conf.write_text(
            "sentinel monitor redis redis-a 6379 2\n", encoding="utf-8"
        )
        for peer in ("redis-sentinel-b", "redis-sentinel-c"):
            self._peer_says(peer, "redis-b")
        self.assertIn("sentinel monitor redis redis-b 6379 2", self._run())

    def test_a_promoted_replica_is_no_longer_a_replica_of_itself(self):
        self.conf.write_text(
            "sentinel monitor redis redis-a 6379 2\n"
            "sentinel config-epoch redis 1\n"
            "sentinel known-replica redis redis-b 6379\n"
            "sentinel known-replica redis redis-c 6379\n",
            encoding="utf-8",
        )
        for peer in ("redis-sentinel-b", "redis-sentinel-c"):
            self._peer_says(peer, "redis-b", epoch=2)
        lines = self._run()
        self.assertIn("sentinel monitor redis redis-b 6379 2", lines)
        self.assertEqual(
            [line for line in lines if "known-replica" in line],
            ["sentinel known-replica redis redis-c 6379"],
        )

    def test_peers_naming_an_unknown_instance_cast_no_vote(self):
        self.conf.write_text(
            "sentinel monitor redis redis-a 6379 2\n", encoding="utf-8"
        )
        self._peer_says("redis-sentinel-b", "redis-gone", epoch=9)
        self.assertIn("sentinel monitor redis redis-a 6379 2", self._run())


if __name__ == "__main__":
    unittest.main()
