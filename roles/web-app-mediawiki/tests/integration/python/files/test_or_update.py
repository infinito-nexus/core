# covers: roles/web-app-mediawiki/files/install/or_update.sh roles/web-app-mediawiki/tests/integration/*/**
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-mediawiki/files/install/or_update.sh"
STUB = '#!/bin/sh\nprintf "%s\\n" "$*" >> "$STUB_LOG"\n'
DB_PASSWORD = "the-database-password"
ADMIN_PASSWORD = "the-admin-password"
SETTINGS = (
    "MW_CUSTOM_IMAGE",
    "MW_LOCALSETTINGS_HOST_PATH",
    "MW_LOCALSETTINGS_CONTAINER_PATH",
    "MW_LOCAL_MOUNT_DIR",
    "MW_LOCAL_PATH",
    "MW_VOLUME_IMAGES",
    "MW_VOLUME_EXTENSIONS",
)


class TestOrUpdate(unittest.TestCase):
    def _run(
        self, table_count: str
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        """Run the script and return its result with the container calls it made.

        Args:
            table_count: the second argument, the number of tables in the database.
        """
        with tempfile.TemporaryDirectory() as tmp:
            stub, log = Path(tmp) / "container", Path(tmp) / "calls"
            stub.write_text(STUB)
            stub.chmod(0o755)
            log.touch()
            arguments = (
                "db-net",
                table_count,
                "db",
                "3306",
                "wiki",
                "wikidb",
                "www-data",
                "mediawiki",
                "1.0",
                "/var/www/html",
                "https://wiki.example",
                "Wiki",
                "admin",
            )
            result = subprocess.run(
                ["bash", "-c", read_text(str(SCRIPT)), "or_update.sh", *arguments],
                input=f"{DB_PASSWORD}\n{ADMIN_PASSWORD}\n",
                capture_output=True,
                text=True,
                env={
                    "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                    "STUB_LOG": str(log),
                    **{name: name.lower() for name in SETTINGS},
                },
                check=False,
            )
            calls = log.read_text().splitlines()  # nocheck: cache-read tempdir fixture
        return result, calls

    def test_an_empty_database_is_installed_and_then_updated(self) -> None:
        result, calls = self._run("0")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 2)
        self.assertIn("run.php install", calls[0])
        self.assertIn("run.php update --quick", calls[1])

    def test_a_database_with_tables_is_only_updated(self) -> None:
        for table_count in ("1", "62"):
            with self.subTest(table_count=table_count):
                result, calls = self._run(table_count)

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(calls), 1)
                self.assertIn("run.php update --quick", calls[0])

    def test_anything_but_a_number_stops_before_the_first_container(self) -> None:
        for table_count in ("", "12.1", "ERROR 1045"):
            with self.subTest(table_count=table_count):
                result, calls = self._run(table_count)

                self.assertEqual(result.returncode, 1)
                self.assertIn("number of tables", result.stderr)
                self.assertEqual(calls, [])

    def test_no_password_reaches_a_command_line(self) -> None:
        _result, calls = self._run("0")

        for password in (DB_PASSWORD, ADMIN_PASSWORD):
            self.assertNotIn(password, "\n".join(calls))


if __name__ == "__main__":
    unittest.main()
