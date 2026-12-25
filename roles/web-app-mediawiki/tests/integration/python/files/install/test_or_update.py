import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-mediawiki/files/install/or_update.sh"
STUBS = Path(__file__).parent / "fixtures"
DB_PASSWORD, ADMIN_PASSWORD = "db $HOME `id` %s\\n", "admin 'single' \"double\" 100%"
PASSWORDS = f"{DB_PASSWORD}\n{ADMIN_PASSWORD}\n"


class TestOrUpdate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("container", "php"):
            (self.root / name).symlink_to(STUBS / f"{name}.sh")
        self.log = self.root / "calls.log"
        self.passwords = self.root / "passwords"
        self.script = read_text(str(SCRIPT))
        self.assertIn("/tmp/", self.script)
        self.script = self.script.replace("/tmp/", f"{self.root}/")

    def run_script(self, stdin, **env):
        """Returns: exit code and the one-shot containers that were started, in their order."""
        self.log.write_text("")
        done = subprocess.run(
            [
                *("bash", "-c", self.script, "or_update.sh", "db-net", "11.8"),
                *("mariadb", "3306", "wiki", "wiki", "www-data", "mediawiki", "1.43"),
                *("/var/www/html", "https://wiki.example", "My Wiki", "administrator"),
            ],
            input=stdin,
            env={
                **os.environ,
                "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(self.log),
                "STUB_PASSWORDS": str(self.passwords),
                "STUB_TABLES": "0",
                "STUB_FAIL": "",
                "MW_CUSTOM_IMAGE": "mediawiki-custom",
                "MW_LOCALSETTINGS_HOST_PATH": "/opt/wiki/LocalSettings.php",
                "MW_LOCALSETTINGS_CONTAINER_PATH": "/var/www/html/LocalSettings.php",
                "MW_LOCAL_MOUNT_DIR": "/opt/wiki/local",
                "MW_LOCAL_PATH": "/var/www/local",
                "MW_VOLUME_IMAGES": "images",
                "MW_VOLUME_EXTENSIONS": "extensions",
                **env,
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        return done.returncode, [line.partition(":")[0] for line in self.calls()]

    def calls(self):
        return self.log.read_text().splitlines()  # nocheck: cache-read tempdir

    def test_an_empty_database_is_installed_before_the_update(self):
        self.assertEqual(
            self.run_script(PASSWORDS), (0, ["probe", "install", "update"])
        )

    def test_a_database_with_tables_is_only_updated(self):
        self.assertEqual(
            self.run_script(PASSWORDS, STUB_TABLES="63"), (0, ["probe", "update"])
        )

    def test_both_passwords_arrive_literally_and_in_no_process_list(self):
        self.run_script(PASSWORDS)
        self.assertEqual(
            self.passwords.read_text(),  # nocheck: cache-read tempdir
            PASSWORDS,
        )
        for password in (DB_PASSWORD, ADMIN_PASSWORD):
            self.assertNotIn(password, "\n".join(self.calls()))

    def test_a_failed_install_is_not_followed_by_an_update(self):
        code, steps = self.run_script(PASSWORDS, STUB_FAIL="install")
        self.assertNotEqual(code, 0)
        self.assertEqual(steps, ["probe", "install"])

    def test_a_missing_password_starts_nothing(self):
        for stdin in ("", f"{DB_PASSWORD}\n", f"\n{ADMIN_PASSWORD}\n", "db\n\n"):
            with self.subTest(stdin=stdin):
                code, steps = self.run_script(stdin)
                self.assertNotEqual(code, 0)
                self.assertEqual(steps, [])

    def test_the_update_reaches_an_object_store_on_another_network(self):
        for objstore, networks in (
            ("objstore-net", ["db-net", "objstore-net"]),
            ("db-net", ["db-net"]),
            ("", ["db-net"]),
        ):
            with self.subTest(objstore=objstore):
                self.run_script(PASSWORDS, MW_NETWORK_OBJSTORE=objstore)
                words = self.calls()[-1].split()
                joined = [
                    words[index + 1]
                    for index, word in enumerate(words)
                    if word == "--network"
                ]
                self.assertEqual(joined, networks)


if __name__ == "__main__":
    unittest.main()
