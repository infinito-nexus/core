from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/svc-db-openldap/files/shell/entrypoint.sh"
FIXTURES = Path(__file__).parent / "fixtures"
PROGRAMS = ("chown", "slappasswd", "slaptest", "slapadd", "slapd")
AWKWARD = 'it\'s "$HOME" `id` \\n 100%'


class TestEntrypoint(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.calls = self.root / "calls"
        self.config = self.root / "slapd.d"
        self.data = self.root / "data"
        self.bin = self.root / "bin"
        self.calls.mkdir()
        self.bin.mkdir()
        for program in PROGRAMS:
            (self.bin / program).symlink_to(FIXTURES / "openldap.sh")
        source = read_text(str(SCRIPT))
        for literal, path in {
            "/etc/ldap/slapd.d": self.config,
            "/var/lib/ldap": self.data,
            "/tmp/slapd.conf": self.root / "slapd.conf",
            "/run/slapd": self.root / "run",
            "/usr/sbin/slapd": self.bin / "slapd",
        }.items():
            self.assertIn(literal, source)
            source = source.replace(literal, str(path))
        self.script = self.root / "entrypoint.sh"
        self.script.write_text(source)
        self.env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "LDAP_SUFFIX": "dc=home,dc=example,dc=test",
            "LDAP_ROOT_DN": "cn=administrator,dc=home,dc=example,dc=test",
            "LDAP_ROOT_PW": AWKWARD,
            "LDAP_LOG_LEVEL": "stats",
            "LDAP_DIRECTORY_EDITOR_GROUP_DNS": "cn=directory editors;cn=app",
            "STUB_CALLS": str(self.calls),
            "STUB_DATA": str(self.data),
        }

    def start(self, failing: str, **variables: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.script)],
            env={**self.env, "STUB_FAILING": failing, **variables},
            capture_output=True,
            text=True,
            check=False,
        )

    def started(self) -> bool:
        return (self.calls / "slapd").exists()

    def content(self, path: Path) -> str:
        return path.read_text()  # nocheck: cache-read tempdir

    def test_a_first_start_creates_the_directory_of_the_suffix(self) -> None:
        done = self.start(failing="")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(self.started())
        entry = self.content(self.data / "data.mdb").splitlines()
        self.assertIn("dn: dc=home,dc=example,dc=test", entry)
        self.assertIn("dc: home", entry)

    def test_every_editor_group_may_write_entries_and_passwords(self) -> None:
        self.start(failing="")
        converted = self.content(self.config / "cn=config/converted")
        rules = {
            rule.splitlines()[0]: [line.strip() for line in rule.splitlines()]
            for rule in converted.split("access to ")[1:]
        }
        for target in ("attrs=userPassword", "*"):
            for group in ("cn=directory editors", "cn=app"):
                with self.subTest(target=target, group=group):
                    member = (f'by group.exact="{group}" ', "by users ", "by * ")
                    first = next(
                        line for line in rules[target] if line.startswith(member)
                    )
                    self.assertEqual(
                        first,
                        f"{member[0]}write",
                        "slapd stops at the first clause that matches a member",
                    )

    def test_the_root_password_reaches_the_hash_program_on_stdin_only(self) -> None:
        self.start(failing="")
        self.assertEqual(self.content(self.calls / "stdin of slappasswd"), AWKWARD)
        for program in PROGRAMS:
            self.assertNotIn(AWKWARD, self.content(self.calls / program))
        self.assertNotIn(AWKWARD, self.content(self.config / "cn=config/converted"))

    def test_a_second_start_keeps_configuration_and_data(self) -> None:
        (self.config / "cn=config").mkdir(parents=True)
        self.data.mkdir()
        changed = self.config / "cn=config/changed at runtime"
        changed.write_text("overlay")
        (self.data / "data.mdb").write_text("accounts")
        done = self.start(failing="")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(self.started())
        self.assertTrue(changed.exists(), "a restart dropped the live configuration")
        self.assertEqual(self.content(self.data / "data.mdb"), "accounts")

    def test_an_unfinished_configuration_is_rebuilt_and_the_data_is_kept(self) -> None:
        self.config.mkdir()
        (self.config / "leftover.ldif").touch()
        self.data.mkdir()
        (self.data / "data.mdb").write_text("accounts")
        done = self.start(failing="")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([path.name for path in self.config.iterdir()], ["cn=config"])
        self.assertEqual(self.content(self.data / "data.mdb"), "accounts")

    def test_the_server_does_not_start_on_a_failed_first_start(self) -> None:
        for program in ("slaptest", "slapadd"):
            with self.subTest(program=program):
                done = self.start(failing=program)
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertIn("[FATAL]", done.stderr)
                self.assertFalse(self.started())

    def test_an_empty_setting_stops_the_start_before_anything_is_written(self) -> None:
        for name in (
            "LDAP_SUFFIX",
            "LDAP_ROOT_DN",
            "LDAP_ROOT_PW",
            "LDAP_LOG_LEVEL",
            "LDAP_DIRECTORY_EDITOR_GROUP_DNS",
        ):
            with self.subTest(name=name):
                done = self.start(**{name: ""}, failing="")
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertIn(name, done.stderr)
                self.assertFalse(self.config.exists())


if __name__ == "__main__":
    unittest.main()
