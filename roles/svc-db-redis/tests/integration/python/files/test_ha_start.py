"""Run the Redis HA start-up wrapper against stub redis-cli/redis-server
binaries and check which role the instance starts in, and that the writable
main config keeps the include as the owner of every setting it declares."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

from ._cluster import BEHIND, PARTIAL

SCRIPT = PROJECT_ROOT / "roles" / "svc-db-redis" / "files" / "shell" / "ha_start.sh"
FIXTURES = Path(__file__).with_name("fixtures")
STUBS = {
    "redis-cli": FIXTURES / "redis" / "cli_stub.sh",
    "redis-server": FIXTURES / "redis" / "server_stub.sh",
    "sleep": FIXTURES / "redis" / "sleep_stub.sh",
}


def _read(path):
    return path.read_text(
        encoding="utf-8"
    )  # nocheck: cache-read  tempdir file the script under test rewrites


class HaStartTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        (self.base / "answers").mkdir()
        for name, fixture in STUBS.items():
            shutil.copy(fixture, self.bin / name)
        self.include = self.base / "infinito.conf"
        self.include.write_text(
            "# owned\nuser default on >pw ~* &* +@all\nmaxmemory 100mb\n",
            encoding="utf-8",
        )
        self.conf = self.base / "redis.conf"
        self.sentinel_password = self.base / "sentinel.pass"
        self.sentinel_password.write_text("sentinel-pw", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _sentinel_says(self, sentinel, master, epoch=0, replicas=2):
        """Args:
        sentinel: the Sentinel that answers.
        master: the instance it names.
        epoch: the number of the failover that made it the master.
        replicas: how many replicas it remembers.
        """
        answers = self.base / "answers"
        (answers / sentinel).write_text(f"{master}\n6379\n", encoding="utf-8")
        (answers / f"{sentinel}.MASTER").write_text(
            f"name\nredis\nip\n{master}\nport\n6379\nflags\nmaster\n"
            f"config-epoch\n{epoch}\nnum-slaves\n{replicas}\nnum-other-sentinels\n2\n",
            encoding="utf-8",
        )

    def _sentinels_know(self, **known):
        """Args:
        known: per Sentinel the master it names and the number of replicas it remembers.
        """
        for sentinel, (master, replicas) in known.items():
            self._sentinel_says(f"s-{sentinel}", master, replicas=replicas)

    def _hold_data(self):
        (self.base / "appendonlydir").mkdir()
        (self.base / "appendonlydir" / "appendonly.aof.manifest").touch()

    def _is_running(self, instance):
        (self.base / "answers" / f"{instance}.PING").write_text(
            "NOAUTH Authentication required.\n", encoding="utf-8"
        )

    def _environment(self, self_name):
        env = os.environ.copy()
        env.update(
            {
                "PATH": f"{self.bin}:{env['PATH']}",
                "FAKE_DIR": str(self.base),
                "STUB_EXPECTED_AUTH": "sentinel-pw",
                "REDIS_HA_SELF": self_name,
                "REDIS_HA_BOOTSTRAP": "redis-a",
                "REDIS_HA_MASTER_NAME": "redis",
                "REDIS_HA_INSTANCES": "redis-a redis-b redis-c",
                "REDIS_HA_SENTINELS": "s-a s-b s-c",
                "REDIS_HA_INCLUDE": str(self.include),
                "REDIS_HA_CONF": str(self.conf),
                "REDIS_HA_SENTINEL_PASSWORD_FILE": str(self.sentinel_password),
                "REDIS_HA_PORT": "6379",
                "REDIS_HA_SENTINEL_PORT": "26379",
                "REDIS_PASSWORD": "redis-pw",
            }
        )
        return env

    def _run(self, self_name="redis-b"):
        subprocess.run(
            ["sh", str(SCRIPT)],
            env=self._environment(self_name),
            check=True,
            timeout=15,
            capture_output=True,
        )
        return _read(self.base / "argv").split("\n")[:-1]

    def _assert_waits(self, self_name):
        """The wrapper waits for three rounds and then ends on the SIGTERM of the sleep stub.

        Returns:
            what it said.
        """
        (self.base / "rounds").unlink(missing_ok=True)
        done = subprocess.run(
            ["sh", str(SCRIPT)],
            env=self._environment(self_name),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(done.returncode, 143, done.stderr)
        self.assertIn("waiting for the Sentinels", done.stderr)
        self.assertFalse((self.base / "argv").exists())
        return done.stderr

    def _replicaof(self, argv):
        if "--replicaof" not in argv:
            return None
        first = argv.index("--replicaof") + 1
        return argv[first : first + 2]

    def _marked_unfinished(self):
        return (self.base / PARTIAL).exists()

    def test_starts_as_replica_of_the_master_sentinels_report(self):
        self._sentinel_says("s-a", "redis-c")
        self._sentinel_says("s-b", "redis-c")
        self._is_running("redis-c")
        self.assertEqual(self._replicaof(self._run()), ["redis-c", "6379"])

    def test_an_empty_replica_waits_until_its_master_runs(self):
        self._sentinel_says("s-a", "redis-a")
        self._assert_waits("redis-b")
        self._is_running("redis-a")
        self.assertEqual(self._replicaof(self._run()), ["redis-a", "6379"])

    def test_no_instance_follows_a_master_outside_the_group(self):
        self._sentinel_says("s-a", "redis-gone")
        self._is_running("redis-gone")
        self._assert_waits("redis-b")
        self._hold_data()
        self.assertIsNone(self._replicaof(self._run()))

    def test_an_empty_instance_waits_while_no_sentinel_answers(self):
        self._is_running("redis-a")
        self._assert_waits("redis-b")

    def test_starts_as_master_when_sentinels_name_itself(self):
        self.conf.write_text("include x\nreplicaof redis-a 6379\n", encoding="utf-8")
        self._hold_data()
        self._sentinel_says("s-a", "redis-b")
        self.assertEqual(self._replicaof(self._run()), ["no", "one"])

    def test_an_empty_replica_may_not_lead_until_its_first_copy_is_complete(self):
        self._sentinel_says("s-a", "redis-a")
        self._is_running("redis-a")
        argv = self._run()
        self.assertEqual(argv[argv.index("--replica-priority") + 1], "0")
        self.assertTrue(self._marked_unfinished())

    def test_a_first_copy_is_complete_only_once_it_is_on_the_disk(self):
        self._sentinel_says("s-a", "redis-a")
        self._is_running("redis-a")
        (self.base / "answers" / ".CONFIG").write_text("OK\n", encoding="utf-8")
        for missing in (
            {"master_link_status": "down"},
            {"aof_rewrite_in_progress": "1"},
            {"aof_rewrite_scheduled": "1"},
            {"aof_last_bgrewrite_status": "err"},
            {},
        ):
            with self.subTest(**missing):
                info = {
                    "role": "slave",
                    "master_link_status": "up",
                    "aof_rewrite_in_progress": "0",
                    "aof_rewrite_scheduled": "0",
                    "aof_last_bgrewrite_status": "ok",
                    **missing,
                }
                (self.base / "answers" / ".INFO").write_bytes(
                    "".join(f"{key}:{info[key]}\r\n" for key in info).encode()
                )
                (self.base / "rounds").unlink(missing_ok=True)
                self._run()
                self.assertEqual(self._marked_unfinished(), bool(missing))

    def test_an_instance_with_data_may_lead(self):
        self._hold_data()
        self._sentinel_says("s-a", "redis-a")
        self.assertNotIn("--replica-priority", self._run())
        self.assertFalse(self._marked_unfinished())

    def _missed_the_failover_to_redis_c(self):
        """This instance holds the data of redis-a, and a failover made redis-c the master."""
        self._hold_data()
        self.conf.write_text(
            f"include {self.include}\nreplicaof redis-a 6379\n", encoding="utf-8"
        )
        for sentinel in ("s-a", "s-b"):
            self._sentinel_says(sentinel, "redis-c", epoch=1)

    def _assert_may_not_lead(self, argv, data_of):
        self.assertEqual(argv[argv.index("--replica-priority") + 1], "0")
        self.assertEqual(_read(self.base / BEHIND), f"{data_of}\n")

    def test_an_instance_that_missed_a_failover_may_not_lead(self):
        self._missed_the_failover_to_redis_c()
        self._assert_may_not_lead(self._run(), "redis-a")

    def test_the_master_of_before_a_failover_may_not_lead(self):
        self._missed_the_failover_to_redis_c()
        self.conf.write_text(f"include {self.include}\n", encoding="utf-8")
        self._assert_may_not_lead(self._run(), "redis-b")

    def test_a_restart_before_the_copy_does_not_make_an_instance_electable(self):
        self._missed_the_failover_to_redis_c()
        self._run()
        self.conf.write_text(
            f"include {self.include}\nreplicaof redis-c 6379\n", encoding="utf-8"
        )
        self._assert_may_not_lead(self._run(), "redis-a")

    def test_an_instance_that_followed_the_named_master_may_lead(self):
        self._missed_the_failover_to_redis_c()
        self.conf.write_text(
            f"include {self.include}\nreplicaof redis-c 6379\n", encoding="utf-8"
        )
        self.assertNotIn("--replica-priority", self._run())
        self.assertFalse((self.base / BEHIND).exists())

    def test_an_instance_may_lead_again_once_it_copied_from_the_named_master(self):
        self._missed_the_failover_to_redis_c()
        (self.base / "answers" / ".CONFIG").write_text("OK\n", encoding="utf-8")
        for missing in (
            {"master_host": "redis-a"},
            {"master_link_status": "down"},
            {"aof_rewrite_in_progress": "1"},
            {},
        ):
            with self.subTest(**missing):
                info = {
                    "role": "slave",
                    "master_host": "redis-c",
                    "master_link_status": "up",
                    "aof_rewrite_in_progress": "0",
                    "aof_rewrite_scheduled": "0",
                    "aof_last_bgrewrite_status": "ok",
                    **missing,
                }
                (self.base / "answers" / ".INFO").write_bytes(
                    "".join(f"{key}:{info[key]}\r\n" for key in info).encode()
                )
                (self.base / "rounds").unlink(missing_ok=True)
                self._run()
                self.assertEqual((self.base / BEHIND).exists(), bool(missing))

    def test_an_unfinished_first_copy_counts_as_empty(self):
        self._hold_data()
        (self.base / PARTIAL).touch()
        self._sentinel_says("s-a", "redis-a")
        self._assert_waits("redis-b")

    def test_an_empty_instance_follows_the_one_of_two_named_masters_that_runs(self):
        for dead, alive in (("redis-a", "redis-c"), ("redis-c", "redis-a")):
            with self.subTest(dead=dead):
                self._sentinel_says("s-a", dead)
                self._sentinel_says("s-b", alive)
                (self.base / "answers" / f"{dead}.PING").unlink(missing_ok=True)
                self._is_running(alive)
                self.assertEqual(self._replicaof(self._run()), [alive, "6379"])

    def test_on_a_tie_an_empty_instance_follows_the_other_master(self):
        for other in ("redis-a", "redis-c"):
            with self.subTest(other=other):
                self._sentinels_know(a=("redis-b", 0), b=(other, 1))
                self._is_running(other)
                self.assertEqual(self._replicaof(self._run()), [other, "6379"])

    def test_an_empty_founder_waits_while_another_instance_runs(self):
        self._sentinels_know(a=("redis-a", 0), b=("redis-a", 0), c=("redis-a", 0))
        self._is_running("redis-c")
        self._assert_waits("redis-a")

    def test_an_empty_instance_does_not_follow_a_single_stale_sentinel(self):
        self._sentinels_know(a=("redis-b", 2), b=("redis-b", 2), c=("redis-a", 2))
        self._is_running("redis-a")
        self._assert_waits("redis-b")

    def test_an_empty_founder_waits_while_one_sentinel_remembers_a_replica(self):
        self._sentinels_know(a=("redis-a", 0), b=("redis-a", 0), c=("redis-a", 1))
        self._assert_waits("redis-a")

    def test_an_empty_founder_waits_while_one_sentinel_names_another(self):
        self._sentinels_know(a=("redis-a", 0), b=("redis-a", 0), c=("redis-c", 0))
        self._assert_waits("redis-a")

    def test_an_empty_founder_waits_until_every_sentinel_answers(self):
        self._sentinels_know(a=("redis-a", 0), b=("redis-a", 0))
        self._assert_waits("redis-a")
        self.assertFalse(self.conf.exists())

    def test_no_cluster_is_founded_beside_a_snapshot_redis_would_not_read(self):
        snapshot = self.base / "dump.rdb"
        snapshot.write_bytes(b"REDIS")
        self._sentinels_know(a=("redis-a", 0), b=("redis-a", 0), c=("redis-a", 0))
        self.assertIn(str(snapshot), self._assert_waits("redis-a"))

    def test_append_only_files_of_the_older_layout_count_as_data(self):
        (self.base / "appendonly.aof").write_bytes(b"*1\r\n")
        self._sentinel_says("s-a", "redis-a")
        self.assertEqual(self._replicaof(self._run("redis-a")), ["no", "one"])

    def test_majority_of_answers_wins_over_a_stale_sentinel(self):
        self._hold_data()
        self._sentinel_says("s-a", "redis-a")
        self._sentinel_says("s-b", "redis-c")
        self._sentinel_says("s-c", "redis-c")
        self.assertEqual(self._replicaof(self._run()), ["redis-c", "6379"])

    def test_the_last_failover_wins_over_a_majority_that_missed_it(self):
        self._sentinel_says("s-a", "redis-a", epoch=1)
        self._sentinel_says("s-b", "redis-a", epoch=1)
        self._sentinel_says("s-c", "redis-c", epoch=2)
        self._is_running("redis-a")
        self._is_running("redis-c")
        self.assertEqual(self._replicaof(self._run()), ["redis-c", "6379"])
        self._hold_data()
        (self.base / PARTIAL).unlink()
        self.assertEqual(self._replicaof(self._run()), ["redis-c", "6379"])

    def test_an_instance_with_data_does_not_copy_on_the_word_of_one_sentinel(self):
        self._hold_data()
        self.conf.write_text(f"include {self.include}\n", encoding="utf-8")
        self._sentinel_says("s-a", "redis-a")
        self.assertIsNone(self._replicaof(self._run()))
        self.assertEqual(_read(self.conf), f"include {self.include}\n")

    def test_no_sentinel_answer_keeps_the_config_file_role(self):
        self._hold_data()
        argv = self._run()
        self.assertIsNone(self._replicaof(argv))
        self.assertIn("replicaof redis-a 6379", _read(self.conf))

    def test_fresh_bootstrap_instance_seeds_no_replicaof(self):
        (self.base / PARTIAL).touch()
        self._sentinels_know(a=("redis-a", 0), b=("redis-a", 0), c=("redis-a", 0))
        self.assertEqual(self._replicaof(self._run(self_name="redis-a")), ["no", "one"])
        self.assertEqual(_read(self.conf), f"include {self.include}\n")
        self.assertFalse(self._marked_unfinished())

    def test_an_empty_bootstrap_instance_seeds_the_master_it_follows(self):
        self._sentinel_says("s-a", "redis-c")
        self._is_running("redis-c")
        self._run(self_name="redis-a")
        self.assertIn("replicaof redis-c 6379", _read(self.conf))

    def test_seeded_config_is_kept_but_include_owned_lines_are_dropped(self):
        self.conf.write_text(
            f"include {self.include}\nreplicaof redis-c 6379\n"
            "# Generated by CONFIG REWRITE\nuser default on >old ~* +@all\n"
            "maxmemory 1mb\nreplica-priority 0\nsave 3600 1\n",
            encoding="utf-8",
        )
        self._hold_data()
        self._run()
        self.assertEqual(
            _read(self.conf).splitlines(),
            [
                f"include {self.include}",
                "replicaof redis-c 6379",
                "# Generated by CONFIG REWRITE",
                "save 3600 1",
            ],
        )

    def test_announces_its_own_service_name(self):
        self._hold_data()
        argv = self._run()
        self.assertEqual(argv[0], str(self.conf))
        self.assertEqual(argv[argv.index("--replica-announce-ip") + 1], "redis-b")


if __name__ == "__main__":
    unittest.main()
