# covers: roles/web-app-polis/files/shell/database.sh roles/web-app-polis/files/sql/password.sql roles/web-app-polis/meta/volumes.yml
from __future__ import annotations

import os
import pwd
import subprocess
import tempfile
import unittest
from pathlib import Path, PurePosixPath

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

ROLE = PROJECT_ROOT / "roles" / "web-app-polis"
SCRIPT = ROLE / "files" / "shell" / "database.sh"
STATEMENT = ROLE / "files" / "sql" / "password.sql"
FIXTURES = Path(__file__).parent / "fixtures"
PROGRAMS = {
    "docker-entrypoint.sh": "docker-entrypoint.sh",
    "gosu": "gosu.sh",
    "id": "id.sh",
}


def start(exists: str, uid: str, sql: str) -> tuple[int, list[str]]:
    """
    Args:
        exists: ``true`` for a volume that holds a database, else empty.
        uid: the user the container starts as.
        sql: the exit code of the statement.

    Returns:
        The exit code of the start and what it did, in order.
    """
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        mounted = base / "mounted"
        mounted.mkdir()
        programs = base / "bin"
        programs.mkdir()
        (mounted / SCRIPT.name).write_text(read_text(str(SCRIPT)))
        (mounted / STATEMENT.name).write_text(read_text(str(STATEMENT)))
        for name, fixture in PROGRAMS.items():
            (programs / name).write_text(read_text(str(FIXTURES / fixture)))
            (programs / name).chmod(0o755)
        done = subprocess.run(
            ["bash", str(mounted / SCRIPT.name)],
            env={
                "PATH": f"{programs}{os.pathsep}{os.environ['PATH']}",
                "PGDATA": directory,
                "FIXTURE_EXISTS": exists,
                "FIXTURE_UID": uid,
                "FIXTURE_SQL": sql,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode, done.stdout.splitlines()


class TestDatabaseStart(unittest.TestCase):
    def test_an_existing_database_takes_the_password_before_it_serves(self) -> None:
        self.assertEqual(
            start("true", uid="70", sql="0"),
            (
                0,
                [
                    "directories",
                    "socket server up",
                    "statement password.sql",
                    "socket server down",
                    "server postgres",
                ],
            ),
        )

    def test_a_new_volume_is_left_to_the_image(self) -> None:
        self.assertEqual(start("", uid="70", sql="0"), (0, ["server postgres"]))

    def test_root_becomes_the_owner_of_the_data_before_the_server_starts(self) -> None:
        code, steps = start("true", uid="0", sql="0")
        self.assertEqual(code, 0)
        owner = pwd.getpwuid(os.getuid()).pw_name
        self.assertLess(steps.index(f"as {owner}"), steps.index("socket server up"))
        self.assertEqual(steps.count("statement password.sql"), 1)

    def test_a_refused_password_stops_the_start(self) -> None:
        code, steps = start("true", uid="70", sql="3")
        self.assertNotEqual(code, 0)
        self.assertNotIn("server postgres", steps)

    def test_the_container_finds_both_files_side_by_side(self) -> None:
        volumes = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_VOLUMES)))
        targets = {
            PurePosixPath(volume["source"].split("'")[-2]).name: PurePosixPath(
                mount["target"]
            )
            for volume in volumes.values()
            if volume["type"] == "config"
            for mount in volume["mounts"]
            if mount["service"] == "database"
        }
        self.assertEqual(
            targets[STATEMENT.name], targets[SCRIPT.name].with_name(STATEMENT.name)
        )


if __name__ == "__main__":
    unittest.main()
