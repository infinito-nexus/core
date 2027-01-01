import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

ENTRYPOINT = PROJECT_ROOT / "roles/svc-db-mariadb/files/shell/ha_entrypoint.sh"
DATADIR = "/var/lib/mysql"
RELAY = "/opt/elector/seed_relay.py"
DONOR = "mgr-02"
REQUEST = "python3 -m infinito_elector.mariadb_seed request"
ATTACH = f"python3 -m infinito_elector.mariadb_seed attach {DONOR}"
ELECTOR = "python3 -m infinito_elector"
FINAL = "final server"
COUNTED = {"MARIADB_HA_FAILED_STARTS": "2"}

FIXTURES = Path(__file__).with_name("fixtures")
STUBS = {
    "gosu": FIXTURES / "gosu_stub.sh",
    "python3": FIXTURES / "python3/seed_request_stub.sh",
    "mbstream": FIXTURES / "mbstream_stub.sh",
    "mariadb-backup": FIXTURES / "logging_stub.sh",
    "docker-entrypoint.sh": FIXTURES / "docker_entrypoint/stub.sh",
    "mariadb-admin": FIXTURES / "mariadb/admin_stub.sh",
    "mariadb": FIXTURES / "mariadb/stub.sh",
    "chown": FIXTURES / "succeeding_stub.sh",
    "flock": FIXTURES / "succeeding_stub.sh",
    "sleep": FIXTURES / "succeeding_stub.sh",
}


class HaEntrypointCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        source = read_text(str(ENTRYPOINT))
        self.assertIn(DATADIR, source)
        self.datadir = root / "datadir"
        self.datadir.mkdir()
        self.script = root / "ha_entrypoint.sh"
        self.script.write_text(source.replace(DATADIR, str(self.datadir)))
        bin_dir = root / "bin"
        bin_dir.mkdir()
        for name, fixture in STUBS.items():
            shutil.copy(fixture, bin_dir / name)
        self.log = root / "calls.log"
        self.log.touch()
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "REAL_SLEEP": shutil.which("sleep"),
            "STUB_LOG": str(self.log),
            "STUB_DONOR": DONOR,
            "STUB_DATADIR": str(self.datadir),
            "ELECTOR_HOST_ID": "mgr-01",
            "ELECTOR_MARIADB_LOCAL_USER": "mysql",
            "ELECTOR_MARIADB_SOCKET": str(root / "mysqld.sock"),
            "ELECTOR_SEED_RELAY": RELAY,
            "ELECTOR_REPLICATION_PASSWORD_FILE": str(root / "replication"),
            "MARIADB_SEED_PORT": "4444",
        }

    def start(self, bootstrap, **env):
        done = subprocess.run(
            ["bash", str(self.script), "mariadbd"],
            env={**self.env, "MARIADB_HA_BOOTSTRAP": bootstrap, **env},
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        self.assertEqual(done.returncode, 1, done.stderr)
        return done.stderr

    def calls(self):
        log = self.log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        return log.splitlines()

    def index(self, calls, wanted):
        matches = [number for number, call in enumerate(calls) if call == wanted]
        self.assertEqual(len(matches), 1, f"{wanted!r} in {calls}")
        return matches[0]

    def assert_seeded(self, request):
        calls = self.calls()
        receive = f"python3 {RELAY} recv 4444 {self.env['ELECTOR_REPLICATION_PASSWORD_FILE']} 600"
        prepare = f"mariadb-backup --prepare --target-dir={self.datadir}"
        order = [
            self.index(calls, wanted)
            for wanted in (request, receive, prepare, FINAL, ATTACH, ELECTOR)
        ]
        self.assertEqual(order, sorted(order), calls)
        self.assertTrue((self.datadir / ".infinito-ha-ready").exists())
        self.assertFalse((self.datadir / ".infinito-ha-reseed").exists())
        self.assertFalse((self.datadir / ".infinito-ha-partial").exists())


class TestHaEntrypointSeeding(HaEntrypointCase):
    def test_an_empty_instance_seeds_itself_from_a_peer_and_marks_itself_ready(self):
        self.start("0")
        self.assert_seeded(REQUEST)

    def test_a_partial_seed_left_by_a_crash_is_discarded_and_seeded_again(self):
        (self.datadir / "ibdata1").write_text("partial")
        (self.datadir / ".infinito-ha-partial").touch()
        self.start("0")
        self.assert_seeded(REQUEST)
        self.assertFalse((self.datadir / "ibdata1").exists())

    def test_a_copy_whose_partner_fell_silent_is_asked_for_again(self):
        self.start("0", STUB_RECEIVE_CODE="1")
        self.assertNotIn(FINAL, self.calls())
        self.assertFalse((self.datadir / ".infinito-ha-ready").exists())
        self.log.write_text("")
        self.start("0")
        self.assert_seeded(REQUEST)

    def test_a_diverged_copy_is_replaced_by_a_seed(self):
        (self.datadir / "mysql").mkdir()
        (self.datadir / "ibdata1").write_text("diverged")
        (self.datadir / ".infinito-ha-reseed").touch()
        self.start("0")
        self.assert_seeded(f"{REQUEST} diverged")
        self.assertFalse((self.datadir / "ibdata1").exists())

    def as_user(self):
        """Run the script as somebody who may neither change to another user
        nor give a file away."""
        for name, fixture in (("id", "user_id_stub.sh"), ("gosu", "refusing_stub.sh")):
            shutil.copy(FIXTURES / fixture, self.script.parent / "bin" / name)
        shutil.copy(FIXTURES / "refusing_stub.sh", self.script.parent / "bin/chown")

    def test_without_root_it_seeds_itself_as_the_user_it_runs_as(self):
        self.as_user()
        self.start("0")
        self.assert_seeded(REQUEST)

    def test_the_named_founder_is_complete_as_soon_as_its_server_runs(self):
        self.as_user()
        answer = {"STUB_REQUEST_CODE": "5", "MARIADB_HA_FOUNDER": "mgr-01"}
        self.start("0", **answer)
        calls = self.calls()
        self.assertLess(
            self.index(calls, f"{REQUEST} founder"), self.index(calls, ELECTOR)
        )
        self.assertTrue((self.datadir / ".infinito-ha-ready").exists())
        self.assertFalse((self.datadir / ".infinito-ha-partial").exists())

    def test_another_instance_than_the_named_founder_only_asks(self):
        self.start("0", MARIADB_HA_FOUNDER="mgr-02")
        self.assert_seeded(REQUEST)

    def test_an_instance_holding_data_never_asks_for_a_seed(self):
        (self.datadir / "mysql").mkdir()
        (self.datadir / ".infinito-ha-ready").touch()
        self.start("0")
        calls = self.calls()
        self.assertNotIn(REQUEST, calls)
        self.assertLess(self.index(calls, FINAL), self.index(calls, ELECTOR))


class TestTheOnlyCopy(HaEntrypointCase):
    """Every other instance is empty, and a write waited for one of them."""

    KEEPS = "docker-entrypoint.sh mariadbd --init-rpl-role=MASTER"

    def setUp(self):
        super().setUp()
        (self.datadir / "mysql").mkdir()
        (self.datadir / ".infinito-ha-ready").touch()

    def test_one_start_keeps_the_writes_that_waited(self):
        (self.datadir / ".infinito-ha-alone").touch()
        self.start("0")
        self.index(self.calls(), self.KEEPS)
        self.log.write_text("")
        self.start("0")
        self.assertNotIn(self.KEEPS, self.calls())
        self.index(self.calls(), "docker-entrypoint.sh mariadbd")

    def test_a_copy_that_does_not_start_keeps_them_when_all_others_are_empty(self):
        for code, wanted in (("0", 1), ("1", 0)):
            with self.subTest(code=code):
                (self.datadir / ".infinito-ha-failed-starts").write_text("one\ntwo\n")
                self.log.write_text("")
                self.start("0", STUB_REQUEST_CODE="75", STUB_ALONE_CODE=code, **COUNTED)
                self.assertEqual(self.calls().count(self.KEEPS), wanted)


class TestAServerThatEndsBeforeItAnswers(HaEntrypointCase):
    def setUp(self):
        super().setUp()
        (self.datadir / "mysql").mkdir()
        (self.datadir / ".infinito-ha-ready").touch()
        (self.datadir / "ibdata1").write_text("old")

    def fail(self, times, **env):
        """
        Args:
            times: how often the instance starts with a server that ends at once.
            env: more of its environment.
        """
        place = self.script.parent / "bin" / "docker-entrypoint.sh"
        (self.datadir.parent / "answers").unlink(missing_ok=True)
        shutil.copy(FIXTURES / "refusing_stub.sh", place)
        for _ in range(times):
            self.start("0", **env)
        shutil.copy(STUBS["docker-entrypoint.sh"], place)

    def requests(self):
        return [call for call in self.calls() if call.startswith(REQUEST)]

    def test_after_enough_of_them_a_peer_gives_a_new_copy(self):
        self.fail(2, **COUNTED)
        self.assertEqual(self.requests(), [])
        self.start("0", **COUNTED)
        self.assert_seeded(f"{REQUEST} diverged")
        self.assertFalse((self.datadir / "ibdata1").exists())

    def test_without_a_donor_the_same_copy_starts_again(self):
        self.fail(2, **COUNTED)
        self.start("0", STUB_REQUEST_CODE="75", **COUNTED)
        calls = self.calls()
        self.assertEqual(self.requests(), [f"{REQUEST} diverged"])
        self.assertLess(self.index(calls, FINAL), self.index(calls, ELECTOR))
        self.assertTrue((self.datadir / "ibdata1").exists())

    def test_a_start_that_answers_ends_the_row(self):
        self.fail(1, **COUNTED)
        self.start("0", **COUNTED)
        self.fail(1, **COUNTED)
        self.start("0", **COUNTED)
        self.assertEqual(self.requests(), [])

    def test_a_form_that_counts_none_keeps_its_copy(self):
        kept = {path.name for path in self.datadir.iterdir()} | {".instance.lock"}
        self.fail(3)
        self.start("0")
        self.assertEqual(self.requests(), [])
        self.assertEqual({path.name for path in self.datadir.iterdir()}, kept)


if __name__ == "__main__":
    unittest.main()
