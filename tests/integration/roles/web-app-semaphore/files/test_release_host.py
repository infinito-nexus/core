from __future__ import annotations

import importlib
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files.release.test_host"
)
LOGIN = _unit.LOGIN


class ReleaseHostTests(unittest.TestCase):
    setUp = _unit.ReleaseHostTests.setUp
    release = _unit.ReleaseHostTests.release
    quoted_customer_line = _unit.ReleaseHostTests.quoted_customer_line
    plant_platform = _unit.ReleaseHostTests.plant_platform

    def test_release_drops_every_platform_key_and_keeps_the_customer_keys(self):
        quoted = self.quoted_customer_line()
        desk = f'from="203.0.113.0/24" {self.second} customer@desk'
        self.plant_platform(
            [
                f'from="198.51.100.7",restrict {self.agent} workspace',
                "# the customer's own keys",
                quoted,
                desk,
            ]
        )
        code, result = self.release()
        self.assertEqual(code, 0)
        self.assertEqual(
            result,
            {
                "kept": 1,
                "removed": {
                    "agent_keys": 2,
                    "app_control_keys": 1,
                    "app_control_sudoers": 1,
                    "backup_keys": 1,
                    "backup_sudoers": 1,
                    "federation_token": 0,
                    "monitoring_agent": 0,
                    "monitoring_key": 0,
                },
            },
        )
        self.assertEqual(
            self.host.keys(LOGIN).read_text(  # nocheck: cache-read tempdir
                encoding="utf-8"
            ),
            f"# the customer's own keys\n{quoted}\n{desk}\n",
        )
        self.assertFalse((self.host.sudoers / "backup").exists())
        self.assertEqual(
            self.host.keys("root").read_text(  # nocheck: cache-read tempdir
                encoding="utf-8"
            ),
            f'restrict,command="uptime" {self.other} ops\n',
        )
        self.assertFalse(self.host.keys("app-control").exists())
        self.assertFalse((self.host.sudoers / "app-control").exists())
        self.assertEqual(
            self.host.keys("backup").read_text(  # nocheck: cache-read tempdir
                encoding="utf-8"
            ),
            "",
        )
        for user in (LOGIN, "root", "backup"):
            with self.subTest(user=user):
                self.assertEqual(self.host.keys(user).stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            sorted(p.name for p in self.host.keys(LOGIN).parent.iterdir()),
            ["authorized_keys"],
        )

    def test_release_refuses_before_any_write_when_no_customer_key_remains(self):
        cases = {
            "agent key only": [f"{self.agent} workspace"],
            "a broken key": [f"{self.agent} workspace", "ssh-ed25519 notakey x"],
            "an unterminated quote": [
                f"{self.agent} workspace",
                f'command="echo {self.customer}',
            ],
            "a forced command only": [
                f"{self.agent} workspace",
                self.quoted_customer_line(),
            ],
            "restrict only": [f"{self.agent} workspace", f"restrict {self.customer}"],
            "an upper-case Command only": [
                f"{self.agent} workspace",
                f'from="a,b",Command="uptime" {self.customer}',
            ],
        }
        for case, lines in cases.items():
            with self.subTest(case):
                self.plant_platform(lines)
                before = self.host.snapshot()
                code, result = self.release()
                self.assertEqual(code, 2)
                self.assertEqual(
                    result,
                    {
                        "refused": "admin would keep no customer key ssh-keygen "
                        "accepts without command= or restrict"
                    },
                )
                self.assertEqual(self.host.snapshot(), before)

    def test_a_second_release_writes_nothing_and_keeps_the_same_keys(self):
        self.plant_platform([f"{self.agent} workspace", self.customer])
        self.assertEqual(self.release()[0], 0)
        after = self.host.snapshot()
        code, result = self.release()
        self.assertEqual(code, 0)
        self.assertEqual(
            result,
            {"kept": 1, "removed": dict.fromkeys(self.mod.COUNTS, 0)},
        )
        self.assertEqual(self.host.snapshot(), after)

    def test_root_as_login_keeps_its_customer_key(self):
        self.plant_platform([self.customer])
        self.host.write(
            self.host.keys("root"), [f"{self.agent} workspace", self.customer]
        )
        code, result = self.release(login="root")
        self.assertEqual(code, 0)
        self.assertEqual(result["removed"]["agent_keys"], 1)
        self.assertEqual(
            self.host.keys("root").read_text(  # nocheck: cache-read tempdir
                encoding="utf-8"
            ),
            f"{self.customer}\n",
        )

    def test_carriage_returns_stay_and_a_commented_key_stays_off(self):
        self.plant_platform([self.customer])
        kept = f"{self.customer} customer\r\n# note\r{self.other} x\r\n"
        self.host.keys(LOGIN).write_bytes(f"{self.agent} workspace\r\n{kept}".encode())
        code, result = self.release()
        self.assertEqual((code, result["kept"]), (0, 1))
        self.assertEqual(result["removed"]["agent_keys"], 2)
        self.assertEqual(
            self.host.keys(LOGIN).read_bytes(),  # nocheck: cache-read tempdir
            kept.encode(),
        )

    def test_an_rsa_key_written_as_rsa_sha2_is_matched_by_its_blob(self):
        rsa_key = (
            rsa.generate_private_key(public_exponent=65537, key_size=2048)
            .public_key()
            .public_bytes(
                serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH
            )
            .decode()
        )
        data = rsa_key.split()[1]
        self.agent = rsa_key
        self.plant_platform(
            [
                f"rsa-sha2-512 {data} workspace",
                f"rsa-sha2-256 {data} again",
                self.customer,
            ]
        )
        self.host.write(self.host.keys("root"), [f"rsa-sha2-256 {data} root"])
        code, result = self.release()
        self.assertEqual((code, result["kept"]), (0, 1))
        self.assertEqual(result["removed"]["agent_keys"], 3)
        self.assertEqual(
            self.host.keys(LOGIN).read_text(  # nocheck: cache-read tempdir
                encoding="utf-8"
            ),
            f"{self.customer}\n",
        )

    def test_an_rsa_sha2_customer_key_counts_as_kept(self):
        rsa_key = (
            rsa.generate_private_key(public_exponent=65537, key_size=2048)
            .public_key()
            .public_bytes(
                serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH
            )
            .decode()
        )
        self.plant_platform(
            [f"{self.agent} workspace", f"rsa-sha2-512 {rsa_key.split()[1]} c"]
        )
        code, result = self.release()
        self.assertEqual((code, result["kept"]), (0, 1))


if __name__ == "__main__":
    unittest.main()
