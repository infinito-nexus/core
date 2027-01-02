# covers: group_vars/all/05_paths.yml roles/svc-db-postgres/files/sql/grants.sql
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from unittest import TestCase, main, mock

from utils.cache.files import read_text
from utils.recovery import databases, grants
from utils.recovery import docker as recovery_docker

RIGHT = b"SELECT 'GRANT USAGE ON SCHEMA queue TO reader' WHERE true \\gexec\n"
PASSWORD = "s3cret"


class Host:
    """An engine whose databases lose every right of a second account in a replay."""

    def __init__(self, rights: dict[str, bytes]) -> None:
        self.rights = dict(rights)
        self.argvs: list[list[str]] = []
        self.sessions = 0
        self.broken = ""
        self.refuses = False

    def run(self, argv, secret="", stdin=None):
        if argv[0] == databases.RESTORE_BIN:
            database = argv[argv.index("--db-name") + 1]
            self.rights.pop(database, None)
            if database == self.broken:
                raise databases.RecoveryError("broken dump")
        return ""

    def docker_exec(self, container, argv, *, stdin, capture, docker_env):
        self.argvs.append(argv)
        self.sessions += 1
        database = argv[argv.index("-d") + 1]
        assert docker_env == {"PGPASSWORD": PASSWORD}
        if stdin == read_text(str(grants.HELD_SQL)).encode():
            return mock.Mock(stdout=self.rights.get(database, b""))
        if self.refuses:
            raise subprocess.CalledProcessError(3, argv)
        self.rights[database] = stdin
        return mock.Mock(stdout=b"")


class TestGrants(TestCase):
    def setUp(self) -> None:
        root = Path(tempfile.mkdtemp())
        self.generation = root / "Backups/abc/backup-docker-to-local/20261231092816"
        for engine, database in (("postgres", "shop"), ("mariadb", "wiki")):
            folder = self.generation / engine / "sql"
            folder.mkdir(parents=True)
            (folder / f"{database}.backup.sql").write_text("")
        self.csv = root / "databases.csv"
        self.csv.write_text(
            "instance;database;username;password\n"
            f"postgres;shop;shop;{PASSWORD}\n"
            f"mariadb;wiki;wiki;{PASSWORD}\n",
            encoding="utf-8",
        )

    def _replay(self, host: Host) -> None:
        with (
            mock.patch.object(grants, "docker_exec", host.docker_exec),
            mock.patch.object(recovery_docker, "_run", host.run),
            mock.patch.object(recovery_docker, "consumers_running", lambda *a, **k: []),
            mock.patch.object(
                recovery_docker, "container_of_volume", lambda *a, **k: "engine"
            ),
        ):
            databases.replay(
                self.generation,
                self.csv,
                engines={"postgres": "postgres", "mariadb": "mariadb"},
            )

    def test_a_second_account_keeps_its_rights_over_a_replay(self) -> None:
        host = Host({"shop": RIGHT})

        self._replay(host)

        self.assertEqual(host.rights, {"shop": RIGHT})
        self.assertFalse([argv for argv in host.argvs if PASSWORD in " ".join(argv)])

    def test_a_database_without_a_second_account_is_only_asked(self) -> None:
        host = Host({})

        self._replay(host)

        self.assertEqual((host.rights, host.sessions), ({}, 1))

    def test_a_replay_that_fails_names_the_rights_it_may_have_dropped(self) -> None:
        for rights, named in (({"shop": RIGHT}, True), ({}, False)):
            host = Host(rights)
            host.broken = "shop"
            with (
                self.subTest(rights),
                self.assertRaisesRegex(databases.RecoveryError, "broken dump") as error,
            ):
                self._replay(host)
            self.assertEqual(RIGHT.decode() in str(error.exception), named)

    def test_rights_the_engine_does_not_take_back_are_named(self) -> None:
        host = Host({"shop": RIGHT})
        host.refuses = True

        with self.assertRaises(databases.RecoveryError) as error:
            self._replay(host)

        self.assertIn(RIGHT.decode(), str(error.exception))

    def test_an_engine_that_refuses_the_question_stops_before_the_replay(self) -> None:
        host = Host({"shop": RIGHT})
        host.docker_exec = mock.Mock(
            side_effect=subprocess.CalledProcessError(2, ["psql"])
        )

        with self.assertRaisesRegex(databases.RecoveryError, "'shop'"):
            self._replay(host)

        self.assertEqual(host.rights, {"shop": RIGHT})


if __name__ == "__main__":
    main()
