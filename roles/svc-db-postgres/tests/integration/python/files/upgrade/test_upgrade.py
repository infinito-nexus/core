from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/svc-db-postgres/files/upgrade/upgrade.sh"
FIXTURES = Path(__file__).parent / "fixtures"
VERSIONS = "/usr/lib/postgresql/"
PROGRAMS = ("pg_ctl", "psql", "pg_controldata", "initdb", "pg_upgrade")
SHIPPED = range(14, 19)
HEALTHY_LIBC_CLUSTER = {"checksums": "1", "provider": "c", "failing": ""}


class TestUpgrade(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.volume = self.root / "volume"
        self.volume.mkdir()
        self.log = self.root / "calls.log"
        self.log.touch()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.bin / "gosu").symlink_to(FIXTURES / "gosu.sh")
        source = read_text(str(SCRIPT))
        self.assertIn(VERSIONS, source)
        self.script = self.root / "upgrade.sh"
        self.script.write_text(source.replace(VERSIONS, f"{self.root}/versions/"))
        for major in SHIPPED:
            programs = self.root / "versions" / str(major) / "bin"
            programs.mkdir(parents=True)
            for program in PROGRAMS:
                (programs / program).symlink_to(FIXTURES / "server.sh")

    def cluster(self, folder: str, major: int) -> Path:
        data = self.volume / folder
        data.mkdir(parents=True, exist_ok=True)
        (data / "PG_VERSION").write_text(f"{major}\n")
        (data / "pg_hba.conf").write_text("rules of the site")
        return data

    def upgrade(
        self,
        *majors: int,
        source: str,
        **stub: str,
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.script)],
            env={
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "TMPDIR": str(self.root),
                "PGROOT": f"{self.volume}/",
                "SOURCE": source,
                "MAJORS": " ".join(map(str, majors)),
                "PG_OS_USER": "postgres",
                "PG_OS_UID": str(os.getuid()),
                "PG_OS_GID": str(os.getgid()),
                "STUB_LOG": str(self.log),
                **{
                    f"STUB_{name.upper()}": value
                    for name, value in (HEALTHY_LIBC_CLUSTER | stub).items()
                },
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def calls(self, major: int, program: str) -> list[list[str]]:
        lines = self.log.read_text().splitlines()  # nocheck: cache-read tempdir
        words = [shlex.split(line) for line in lines]
        return [call[2:] for call in words if call[:2] == [str(major), program]]

    def text(self, name: str) -> str:
        return (self.volume / name).read_text()  # nocheck: cache-read tempdir

    def test_every_major_is_upgraded_from_the_one_before_it(self) -> None:
        self.cluster(".", 14)
        done = self.upgrade(14, 15, 16, source="")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.text("16/docker/PG_VERSION"), "16\n")
        old_of = {
            major: {
                call[call.index("-d") + 1] for call in self.calls(major, "pg_upgrade")
            }
            for major in (15, 16)
        }
        self.assertEqual(
            old_of, {15: {str(self.volume)}, 16: {f"{self.volume}/15/docker"}}
        )

    def test_a_cluster_in_a_subfolder_is_upgraded_in_place_of_the_volume_root(
        self,
    ) -> None:
        self.cluster("17/docker", 17)
        done = self.upgrade(17, 18, source="17/docker")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.text("18/docker/PG_VERSION"), "18\n")

    def test_the_login_rules_and_settings_of_the_site_are_carried_over(self) -> None:
        old = self.cluster(".", 16)
        (old / "postgresql.auto.conf").write_text("max_connections = 400")
        self.upgrade(16, 17, source="")
        self.assertEqual(
            {
                path.name: path.read_text()  # nocheck: cache-read tempdir
                for path in (self.volume / "17/docker").glob("*.conf")
            },
            {
                "pg_hba.conf": "rules of the site",
                "postgresql.auto.conf": "max_connections = 400",
            },
        )

    def test_the_script_that_deletes_the_old_cluster_is_not_left_behind(self) -> None:
        self.cluster(".", 16)
        self.upgrade(16, 17, source="")
        self.assertEqual(
            [path.name for path in (self.volume / "17").iterdir()], ["docker"]
        )

    def test_a_failed_check_changes_nothing_and_names_the_reason(self) -> None:
        self.cluster(".", 16)
        done = self.upgrade(16, 17, failing="pg_upgrade --check", source="")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertEqual(
            [call[-1] for call in self.calls(17, "pg_upgrade")],
            ["--check"],
            "after a failed check the old cluster must not be hard-linked",
        )
        self.assertFalse((self.volume / "17/docker").exists())
        self.assertIn("could not load library postgis-3", done.stderr)

    def test_an_interrupted_upgrade_can_be_repeated(self) -> None:
        self.cluster(".", 16)
        self.upgrade(16, 17, failing="pg_upgrade --check", source="")
        done = self.upgrade(16, 17, source="")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.text("17/docker/PG_VERSION"), "17\n")
        self.assertFalse((self.volume / "17/docker/pg_upgrade_output.d").exists())

    def test_an_existing_new_cluster_is_never_overwritten(self) -> None:
        self.cluster(".", 16)
        self.cluster("17/docker", 17)
        done = self.upgrade(16, 17, source="")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertEqual(self.text("17/docker/pg_hba.conf"), "rules of the site")
        self.assertEqual(self.calls(17, "initdb"), [])

    def test_a_cluster_of_another_major_is_refused_before_a_server_starts(
        self,
    ) -> None:
        self.cluster(".", 15)
        done = self.upgrade(16, 17, source="")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertEqual(self.calls(16, "pg_ctl"), [])

    def test_a_major_the_image_lacks_is_refused_before_a_server_starts(self) -> None:
        newest = max(SHIPPED)
        self.cluster(".", newest)
        done = self.upgrade(newest, newest + 1, source="")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertEqual(self.calls(newest, "pg_ctl"), [])

    def test_an_old_server_that_does_not_start_ends_the_run_with_its_log(self) -> None:
        self.cluster(".", 16)
        done = self.upgrade(16, 17, failing="pg_ctl start", source="")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("FATAL: the reason of the server", done.stderr)
        self.assertEqual(self.calls(17, "initdb"), [])

    def test_the_old_server_is_stopped_before_the_upgrade(self) -> None:
        self.cluster(".", 16)
        self.upgrade(16, 17, source="")
        self.assertEqual(
            [call[-1] for call in self.calls(16, "pg_ctl")], ["start", "stop"]
        )

    def test_the_new_cluster_gets_the_superuser_encoding_and_locale_of_the_old_one(
        self,
    ) -> None:
        self.cluster(".", 14)
        self.upgrade(14, 15, source="")
        (initdb,) = self.calls(15, "initdb")
        self.assertLessEqual(
            {
                "--username=site owner",
                "--encoding=UTF8",
                "--lc-collate=de_DE.utf8",
                "--lc-ctype=C.UTF-8",
            },
            set(initdb),
        )
        for call in self.calls(15, "pg_upgrade"):
            self.assertEqual(call[call.index("-U") + 1], "site owner")

    def test_the_locale_provider_is_read_where_the_old_major_keeps_it(self) -> None:
        for old, provider, expected in (
            (16, "i", {"--locale-provider=icu", "--icu-locale=icu-locale"}),
            (17, "i", {"--locale-provider=icu", "--icu-locale=new-locale"}),
            (17, "b", {"--locale-provider=builtin", "--builtin-locale=new-locale"}),
            (17, "c", set()),
        ):
            with self.subTest(old=old, provider=provider):
                folder = f"{old}{provider}"
                self.cluster(folder, old)
                done = self.upgrade(old, old + 1, source=folder, provider=provider)
                self.assertEqual(done.returncode, 0, done.stderr)
                initdb = self.calls(old + 1, "initdb")[-1]
                self.assertEqual(
                    {word for word in initdb if "locale" in word}, expected
                )
                (self.volume / str(old + 1) / "docker").rename(
                    self.volume / f"done-{folder}"
                )

    def test_an_unknown_locale_provider_is_refused(self) -> None:
        self.cluster(".", 17)
        done = self.upgrade(17, 18, provider="x", source="")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertEqual(self.calls(18, "initdb"), [])

    def test_the_new_cluster_keeps_the_checksum_setting_of_the_old_one(self) -> None:
        for new, checksums, expected in (
            (17, "1", ["--data-checksums"]),
            (17, "0", []),
            (18, "1", ["--data-checksums"]),
            (18, "0", ["--no-data-checksums"]),
        ):
            with self.subTest(new=new, checksums=checksums):
                folder = f"{new}-{checksums}"
                self.cluster(folder, new - 1)
                self.upgrade(new - 1, new, source=folder, checksums=checksums)
                initdb = self.calls(new, "initdb")[-1]
                self.assertEqual(
                    [word for word in initdb if "checksums" in word],
                    expected,
                    "pg_upgrade refuses two clusters that differ in it",
                )
                (self.volume / str(new) / "docker").rename(
                    self.volume / f"done-{folder}"
                )

    def test_one_major_alone_is_no_upgrade(self) -> None:
        self.cluster(".", 16)
        done = self.upgrade(16, source="")
        self.assertNotEqual(done.returncode, 0, done.stdout)


if __name__ == "__main__":
    unittest.main()
