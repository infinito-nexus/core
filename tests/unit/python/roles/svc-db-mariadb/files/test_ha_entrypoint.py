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

LOGGING_STUB = (
    '#!/usr/bin/env bash\nprintf \'%s\\n\' "$(basename "$0") $*" >> "${STUB_LOG}"\n'
)
STUBS = {
    "gosu": '#!/usr/bin/env bash\nshift\nexec "$@"\n',
    "python3": LOGGING_STUB
    + 'if [ "$*" = "-m infinito_elector.mariadb_seed request" ]; then\n'
    + "  printf '%s\\n' \"${STUB_DONOR}\"\n"
    + "fi\n",
    "mbstream": LOGGING_STUB + 'cat > /dev/null\nmkdir -p "$3/mysql"\n',
    "mariadb-backup": LOGGING_STUB,
    "docker-entrypoint.sh": LOGGING_STUB + 'exec "${REAL_SLEEP}" 30\n',
    "mariadb-admin": "#!/bin/sh\nexit 0\n",
    "mariadb": "#!/bin/sh\necho 0\n",
    "chown": "#!/bin/sh\nexit 0\n",
    "flock": "#!/bin/sh\nexit 0\n",
    "sleep": "#!/bin/sh\nexit 0\n",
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
        for name, body in STUBS.items():
            stub = bin_dir / name
            stub.write_text(body)
            stub.chmod(0o755)
        self.log = root / "calls.log"
        self.log.touch()
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "REAL_SLEEP": shutil.which("sleep"),
            "STUB_LOG": str(self.log),
            "STUB_DONOR": DONOR,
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

    def assert_seeded(self):
        calls = self.calls()
        receive = f"python3 {RELAY} recv 4444 {self.env['ELECTOR_REPLICATION_PASSWORD_FILE']} 600"
        prepare = f"mariadb-backup --prepare --target-dir={self.datadir}"
        order = [
            self.index(calls, wanted)
            for wanted in (REQUEST, receive, prepare, ATTACH, ELECTOR)
        ]
        self.assertEqual(order, sorted(order), calls)
        self.assertTrue((self.datadir / ".infinito-ha-ready").exists())
        self.assertFalse((self.datadir / ".infinito-ha-reseed").exists())

    def test_an_empty_instance_seeds_itself_from_a_peer_and_marks_itself_ready(self):
        self.start("0")
        self.assert_seeded()

    def test_a_partial_seed_left_by_a_crash_is_discarded_and_seeded_again(self):
        (self.datadir / "mysql").mkdir()
        (self.datadir / "ibdata1").write_text("partial")
        (self.datadir / ".infinito-ha-reseed").touch()
        self.start("0")
        self.assert_seeded()
        self.assertFalse((self.datadir / "ibdata1").exists())

    def test_an_instance_holding_data_never_asks_for_a_seed(self):
        (self.datadir / "mysql").mkdir()
        (self.datadir / ".infinito-ha-ready").touch()
        self.start("0")
        calls = self.calls()
        self.assertNotIn(REQUEST, calls)
        self.assertIn(ELECTOR, calls)

    def test_an_empty_bootstrap_instance_initialises_itself_instead_of_seeding(self):
        (self.datadir / ".infinito-ha-ready").touch()
        self.start(bootstrap="1")
        self.assertNotIn(REQUEST, self.calls())
        self.assertFalse((self.datadir / ".infinito-ha-reseed").exists())


if __name__ == "__main__":
    unittest.main()
