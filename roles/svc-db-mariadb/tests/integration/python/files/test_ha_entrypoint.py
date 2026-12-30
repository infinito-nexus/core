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


class TestHaEntrypointSeeding(unittest.TestCase):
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

    def start(self, bootstrap):
        done = subprocess.run(
            ["bash", str(self.script), "mariadbd"],
            env={**self.env, "MARIADB_HA_BOOTSTRAP": bootstrap},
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

    def test_an_empty_instance_seeds_itself_from_a_peer_and_marks_itself_ready(self):
        self.start("0")
        self.assert_seeded(REQUEST)

    def test_a_partial_seed_left_by_a_crash_is_discarded_and_seeded_again(self):
        (self.datadir / "ibdata1").write_text("partial")
        (self.datadir / ".infinito-ha-partial").touch()
        self.start("0")
        self.assert_seeded(REQUEST)
        self.assertFalse((self.datadir / "ibdata1").exists())

    def test_a_diverged_copy_is_replaced_by_a_seed(self):
        (self.datadir / "mysql").mkdir()
        (self.datadir / "ibdata1").write_text("diverged")
        (self.datadir / ".infinito-ha-reseed").touch()
        self.start("0")
        self.assert_seeded(f"{REQUEST} diverged")
        self.assertFalse((self.datadir / "ibdata1").exists())

    def test_an_instance_holding_data_never_asks_for_a_seed(self):
        (self.datadir / "mysql").mkdir()
        (self.datadir / ".infinito-ha-ready").touch()
        self.start("0")
        calls = self.calls()
        self.assertNotIn(REQUEST, calls)
        self.assertLess(self.index(calls, FINAL), self.index(calls, ELECTOR))


if __name__ == "__main__":
    unittest.main()
