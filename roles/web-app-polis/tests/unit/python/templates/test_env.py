# covers: roles/web-app-polis/templates/env/*.j2 roles/web-app-polis/vars/main.yml roles/web-app-polis/meta/services.yml roles/web-app-polis/files/patch/*.patch
from __future__ import annotations

import base64
import re
import unittest

from cryptography.hazmat.primitives.serialization import (
    load_pem_private_key,
    load_pem_public_key,
)

from utils.cache.files import read_text

from ._render import NO_MAIL, ROLE, SIGNING_KEY, settings

SERVER = "env/polis.j2"
MAIL = {
    "enabled": True,
    "auth": True,
    "from": "polis@example.com",
    "host": "mail.example.com",
    "port": 465,
    "tls": True,
    "start_tls": False,
    "username": "polis@example.com",
    "password": "fixture",
}


def added_lines(patch: str) -> str:
    """
    Args:
        patch: the file name of a patch of the role.

    Returns:
        The lines the patch adds to the source.
    """
    lines = read_text(str(ROLE / "files" / "patch" / patch)).splitlines()
    return "\n".join(line[1:] for line in lines if re.match(r"\+(?!\+\+ )", line))


class TestServerSettings(unittest.TestCase):
    def test_every_setting_the_access_rules_require_is_rendered(self) -> None:
        required = re.findall(
            r'requiredSetting\("(\w+)"\)', added_lines("access.patch")
        )
        self.assertTrue(required)
        for participation in ("guest", "verified"):
            rendered = settings(SERVER, NO_MAIL, participation)
            for name in required:
                with self.subTest(participation=participation, name=name):
                    self.assertTrue(rendered.get(name))

    def test_the_groups_are_written_as_the_token_carries_them(self) -> None:
        rendered = settings(SERVER, NO_MAIL, "guest")
        for name in ("POLIS_USER_GROUP", "POLIS_ADMINISTRATOR_GROUP"):
            with self.subTest(name=name):
                self.assertTrue(rendered[name].startswith("/roles/"))

    def test_the_public_variable_holds_only_the_public_half(self) -> None:
        rendered = settings(SERVER, NO_MAIL, "guest")
        private, public = (
            base64.b64decode(rendered[name])
            for name in ("JWT_PRIVATE_KEY", "JWT_PUBLIC_KEY")
        )
        self.assertEqual(private.decode(), SIGNING_KEY)
        self.assertNotIn(b"PRIVATE", public)
        self.assertEqual(
            load_pem_public_key(public).public_numbers(),
            load_pem_private_key(private, None).public_key().public_numbers(),
        )

    def test_no_secret_serves_two_purposes(self) -> None:
        rendered = settings(SERVER, NO_MAIL, "guest")
        names = (
            "LOGIN_CODE_PEPPER",
            "ENCRYPTION_PASSWORD_00001",
            "POLIS_MAIL_LINK_KEY",
        )
        self.assertEqual(len({rendered[name] for name in names}), len(names))


class TestMailSettings(unittest.TestCase):
    def setUp(self) -> None:
        self.read = set(re.findall(r"process\.env\.(\w+)", added_lines("mail.patch")))

    def test_the_server_gets_every_setting_the_mail_patch_reads(self) -> None:
        rendered = settings(SERVER, MAIL, "guest")
        self.assertTrue(self.read)
        self.assertEqual(self.read - rendered.keys(), set())

    def test_a_mail_server_gets_one_way_of_encryption_at_most(self) -> None:
        for tls, start_tls, expected in (
            (True, False, ("true", "false")),
            (True, True, ("false", "true")),
            (False, True, ("false", "true")),
            (False, False, ("false", "false")),
        ):
            with self.subTest(tls=tls, start_tls=start_tls):
                mail = {**MAIL, "tls": tls, "start_tls": start_tls}
                rendered = settings(SERVER, mail, "guest")
                self.assertEqual(
                    (rendered["SMTP_TLS"], rendered["SMTP_STARTTLS"]), expected
                )

    def test_a_server_without_a_login_gets_no_credentials(self) -> None:
        with_login = settings(SERVER, MAIL, "guest").keys()
        without = settings(SERVER, {**MAIL, "auth": False}, "guest").keys()
        self.assertEqual(with_login - without, {"SMTP_USERNAME", "SMTP_PASSWORD"})

    def test_an_installation_without_mail_names_no_mail_server(self) -> None:
        with_mail = settings(SERVER, MAIL, "guest").keys()
        without = settings(SERVER, NO_MAIL, "guest").keys()
        smtp = {name for name in self.read if name.startswith("SMTP_")}
        self.assertEqual(with_mail - without, smtp | {"POLIS_FROM_ADDRESS"})


class TestSharedDatabaseUrl(unittest.TestCase):
    def test_server_and_worker_use_the_account_the_database_creates(self) -> None:
        database = settings("env/database.j2", NO_MAIL, "guest")
        for template in (SERVER, "env/math.j2"):
            with self.subTest(template=template):
                url = settings(template, NO_MAIL, "guest")["DATABASE_URL"]
                login = f"{database['POSTGRES_USER']}:{database['POSTGRES_PASSWORD']}@"
                self.assertIn(f"//{login}", url)
                self.assertIn(f"/{database['POSTGRES_DB']}?", url)

    def test_server_and_worker_share_one_statistics_environment(self) -> None:
        self.assertEqual(
            settings(SERVER, NO_MAIL, "guest")["MATH_ENV"],
            settings("env/math.j2", NO_MAIL, "guest")["MATH_ENV"],
        )


if __name__ == "__main__":
    unittest.main()
