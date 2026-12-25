from __future__ import annotations

import contextlib
import gzip
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock
from datetime import datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from . import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-bkp-volume-2-local/files/python/check_generation.py"
SPEC = spec_from_file_location("check_generation", str(SCRIPT))
CHECK = module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(CHECK)

POSTGRES_END = b"--\n-- PostgreSQL database dump complete\n--\n\n\\unrestrict token\n\n"
CLUSTER_END = b"--\n-- PostgreSQL database cluster dump complete\n--\n\n"
MARIADB_END = b"-- Dump completed on 2026-12-25 12:00:00\n"
BODY = b"CREATE TABLE t (a integer);\n" * 200
HOUR = timedelta(hours=1)
FILES = {"database": False, "dumped": False}
DUMPS = {"database": True, "dumped": True}
UNDUMPED = {"database": True, "dumped": False}


class FakeDocker:
    def __init__(self) -> None:
        self.volumes: dict[str, Path] = {}
        self.engines = {"postgres_data": "postgres"}
        self.listing = "app,owner\npostgres,postgres\ntemplate0,postgres\n"

    def __call__(self, *argv: str) -> str:
        if argv[:2] == ("volume", "ls"):
            return "\n".join(self.volumes)
        if argv[:2] == ("volume", "inspect"):
            return json.dumps(
                [
                    {"Name": name, "Mountpoint": str(self.volumes[name])}
                    for name in argv[2:]
                ]
            )
        if argv[0] == "ps":
            return self.engines.get(argv[2].partition("=")[2], "")
        asked = ("--username", "owner", "--dbname", "app")
        if argv[:3] == ("exec", "postgres", "psql") and argv[-4:] == asked:
            return self.listing if "--csv" in argv else ""
        raise subprocess.CalledProcessError(1, argv)


class TestCheckGeneration(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.docker = FakeDocker()
        self.live = self.add_volume("app_data")
        self.engine = self.add_volume("postgres_data")
        (self.live / "sub").mkdir()
        (self.live / "sub" / "photo").write_bytes(b"x" * 1000)
        self.csv = self.root / "databases.csv"
        self.rows("postgres;app;owner;pw")
        self.build(datetime.now().astimezone() + HOUR)

    def add_volume(self, name: str) -> Path:
        mountpoint = self.root / "live" / name
        mountpoint.mkdir(parents=True)
        self.docker.volumes[name] = mountpoint
        return mountpoint

    def rows(self, *rows: str) -> None:
        self.csv.write_text(
            "\n".join(("instance;database;username;password", *rows, "")),
            encoding="utf-8",
        )

    def build(self, started: datetime) -> None:
        """
        Args:
            started: the time the generation is named after.
        """
        self.generation = self.root / started.strftime("%Y%m%d%H%M%S")
        self.copy = self.generation / "app_data" / "files"
        shutil.copytree(self.live, self.copy)
        self.sql = self.generation / "postgres_data" / "sql"
        self.sql.mkdir(parents=True)
        self.dump = self.sql / "app.backup.sql"
        self.dump.write_bytes(BODY + POSTGRES_END)
        self.manifest(app_data=FILES, postgres_data=DUMPS)

    def manifest(self, **volumes: dict[str, bool]) -> None:
        document = {"schema": 1, "volumes": volumes}
        (self.generation / "manifest.json").write_text(
            json.dumps(document), encoding="utf-8"
        )

    def verdict(self, *options: str) -> tuple[int, str]:
        """
        Args:
            options: arguments after the generation and the databases.csv.

        Returns:
            The exit code and everything printed.
        """
        out = io.StringIO()
        with (
            unittest.mock.patch.object(CHECK, "docker", self.docker),
            contextlib.redirect_stdout(out),
        ):
            code = CHECK.main([str(self.generation), str(self.csv), *options])
        return code, out.getvalue()

    def assert_no(self, reason: str, *options: str) -> None:
        code, out = self.verdict(*options)
        self.assertEqual(code, 1, out)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertRegex(out, f"^NO: .*{reason}")

    def assert_yes(self, *options: str) -> None:
        code, out = self.verdict(*options)
        self.assertEqual(code, 0, out)
        self.assertRegex(out, "^YES: ")

    def test_a_complete_generation_is_accepted(self) -> None:
        self.assert_yes()

    def test_a_complete_compressed_dump_is_accepted(self) -> None:
        self.dump.unlink()
        packed = self.sql / "app.backup.sql.gz"
        packed.write_bytes(gzip.compress(BODY + MARIADB_END))
        self.assert_yes()

    def test_a_run_that_did_not_end_is_refused(self) -> None:
        (self.generation / "manifest.json").unlink()
        self.assert_no("did not run to its end")

    def test_a_missing_dump_is_refused(self) -> None:
        self.rows("postgres;app;owner;pw", "postgres;wiki;wiki;pw")
        self.assert_no("0 dumps of database wiki")
        self.assert_yes("--skipped", "wiki")

    def test_two_dumps_of_one_database_are_refused(self) -> None:
        (self.sql / "app.backup.sql.gz").write_bytes(gzip.compress(BODY + POSTGRES_END))
        self.assert_no("2 dumps of database app")

    def test_a_cut_dump_is_refused(self) -> None:
        self.dump.write_bytes(BODY)
        self.assert_no("app.backup.sql is cut")

    def test_an_empty_dump_is_refused(self) -> None:
        self.dump.write_bytes(b"")
        self.assert_no("app.backup.sql is cut")

    def test_a_cut_compressed_dump_is_refused(self) -> None:
        self.dump.unlink()
        packed = gzip.compress(BODY + POSTGRES_END)
        (self.sql / "app.backup.sql.gz").write_bytes(packed[:-20])
        self.assert_no("app.backup.sql.gz is damaged")

    def test_a_garbled_compressed_dump_is_refused(self) -> None:
        self.dump.unlink()
        header = gzip.compress(b"")[:10]
        (self.sql / "app.backup.sql.gz").write_bytes(header + b"\xff" * 50)
        self.assert_no("app.backup.sql.gz is damaged")

    def test_a_cluster_dump_that_ends_after_one_of_its_databases_is_refused(
        self,
    ) -> None:
        self.rows("postgres;*;postgres;pw")
        self.dump.rename(self.sql / "postgres.cluster.backup.sql")
        self.assert_no("postgres.cluster.backup.sql is cut")

    def test_a_complete_cluster_dump_is_accepted(self) -> None:
        self.rows("postgres;*;postgres;pw")
        self.dump.unlink()
        cluster = self.sql / "postgres.cluster.backup.sql"
        cluster.write_bytes(BODY + POSTGRES_END + CLUSTER_END)
        self.assert_yes()

    def test_a_dump_nobody_listed_is_refused(self) -> None:
        self.rows()
        self.assert_no("no dump of volume postgres_data is in databases.csv")

    def test_a_database_copied_as_files_only_is_refused(self) -> None:
        self.rows()
        self.manifest(app_data=FILES, postgres_data=UNDUMPED)
        self.assert_no("postgres_data holds a database without a dump")

    def test_a_database_the_backup_took_for_plain_files_is_refused(self) -> None:
        cluster = self.live / "18" / "docker"
        cluster.mkdir(parents=True)
        (cluster / "PG_VERSION").write_bytes(b"18")
        self.assert_no("app_data holds a database without a dump")
        self.assert_yes("--skipped", "app_data")

    def test_a_postgres_database_nobody_listed_is_refused(self) -> None:
        self.docker.listing += "templates_app,postgres\n"
        self.assert_no("database templates_app on volume postgres_data has no dump")

    def test_each_server_is_asked_with_its_own_account(self) -> None:
        shop = self.add_volume("mariadb_data")
        (shop / "ibdata1").touch()
        (shop / "shop").mkdir()
        sql = self.generation / "mariadb_data" / "sql"
        sql.mkdir(parents=True)
        (sql / "shop.backup.sql").write_bytes(BODY + MARIADB_END)
        self.rows("mariadb;shop;shop;pw", "postgres;app;owner;pw", "db;x;y;pw")
        self.manifest(app_data=FILES, postgres_data=DUMPS, mariadb_data=DUMPS)
        self.assert_yes("--skipped", "x")

    def test_a_mariadb_database_nobody_listed_is_refused(self) -> None:
        (self.engine / "ibdata1").touch()
        for own in ("mysql", "performance_schema", "sys", "lost+found", "#tmp"):
            (self.engine / own).mkdir()
        (self.engine / "app").mkdir()
        (self.engine / "by@002dhand").mkdir()
        self.assert_no("database by-hand on volume postgres_data has no dump")

    def test_a_database_left_out_on_purpose_is_accepted(self) -> None:
        self.docker.listing += "byhand,postgres\n"
        self.assert_yes("--skipped", "byhand")

    def test_an_engine_that_cannot_be_asked_is_refused(self) -> None:
        self.docker.engines.clear()
        self.assert_no("the engine on volume postgres_data is not running")

    def test_an_empty_copy_of_a_volume_with_files_is_refused(self) -> None:
        shutil.rmtree(self.copy / "sub")
        self.assert_no("app_data: 1 of 1 files .* 'sub/photo' .missing")

    def test_an_empty_copy_is_refused_even_when_every_file_changed_since(self) -> None:
        self.build(datetime.now().astimezone() - HOUR)
        shutil.rmtree(self.copy / "sub")
        self.assert_no("app_data: the copy is empty")

    def test_an_empty_volume_is_accepted(self) -> None:
        self.add_volume("spool")
        (self.generation / "spool" / "files").mkdir(parents=True)
        self.manifest(app_data=FILES, postgres_data=DUMPS, spool=FILES)
        self.assert_yes()

    def test_a_cut_file_is_refused(self) -> None:
        (self.copy / "sub" / "photo").write_bytes(b"x" * 999)
        self.assert_no("'sub/photo' .999 of 1000 bytes")

    def test_a_copy_larger_than_its_file_is_refused(self) -> None:
        (self.copy / "sub" / "photo").write_bytes(b"x" * 1001)
        self.assert_no("'sub/photo' .1001 of 1000 bytes")

    def test_a_file_that_only_got_a_new_owner_is_still_compared(self) -> None:
        old = self.live / "sub" / "photo"
        before = (datetime.now().astimezone() - 2 * HOUR).timestamp()
        os.utime(old, (before, before))
        self.build(datetime.now().astimezone() - HOUR)
        (self.live / "log").write_bytes(b"new")
        (self.copy / "log").write_bytes(b"")
        (self.copy / "sub" / "photo").unlink()
        self.assert_no("1 of 1 files .* 'sub/photo' .missing")

    def test_a_file_that_changed_after_the_backup_is_not_held_against_it(self) -> None:
        self.build(datetime.now().astimezone() - HOUR)
        (self.live / "sub" / "photo").write_bytes(b"x" * 5000)
        (self.live / "new").write_bytes(b"new")
        self.assert_yes()
        self.assertIn("2 files were written to since", self.verdict()[1])

    def test_a_volume_the_backup_does_not_hold_is_refused(self) -> None:
        self.add_volume("cache")
        self.assert_no("volume cache of this host is not in the backup")

    def test_a_volume_left_out_on_purpose_is_accepted(self) -> None:
        self.add_volume("cache")
        self.assert_yes("--skipped", "cache")

    def test_a_volume_without_a_live_counterpart_is_refused(self) -> None:
        del self.docker.volumes["app_data"]
        self.assert_no("volume app_data is not on this host")


if __name__ == "__main__":
    unittest.main()
