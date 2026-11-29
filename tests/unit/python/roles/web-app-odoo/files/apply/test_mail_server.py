from __future__ import annotations

import base64
import io
import os
import runpy
import unittest
import unittest.mock as mock
from contextlib import redirect_stdout

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-odoo"
SCRIPT_PATH = ROLE / "files/python/apply/mail_server.py"
VARS_PATH = ROLE / ROLE_FILE_VARS_MAIN
NAME = "infinito.mail_server"
IMPLICIT_TLS = {
    "ODOO_SMTP_ENABLED": "true",
    "ODOO_SMTP_HOST": "mail.example.test",
    "ODOO_SMTP_PORT": "465",
    "ODOO_SMTP_ENCRYPTION": "ssl",
    "ODOO_SMTP_USER": "no-reply@example.test",
}
PASSWORD = "fixture"


def _encryption(tls: bool, start_tls: bool) -> tuple[str, str]:
    """
    Args:
        tls: the ``tls`` field the email lookup resolves.
        start_tls: the ``start_tls`` field the email lookup resolves.

    Returns:
        ``ODOO_SMTP_ENCRYPTION`` and ``ODOO_SMTP_SSL`` as rendered strings.
    """
    variables = load_yaml_any(str(VARS_PATH))
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = bool
    context = {"ODOO_EMAIL": {"tls": tls, "start_tls": start_tls}}
    encryption = env.from_string(variables["ODOO_SMTP_ENCRYPTION"]).render(context)
    context["ODOO_SMTP_ENCRYPTION"] = encryption
    ssl = env.from_string(variables["ODOO_SMTP_SSL"]).render(context)
    return encryption, ssl


class _Record(dict):
    def __bool__(self) -> bool:
        return bool(self.get("name"))

    def write(self, values: dict) -> None:
        self.update(values)
        self.writes += 1

    def unlink(self) -> None:
        self.clear()


class _Servers:
    def __init__(self, record: _Record) -> None:
        self.record = record
        self.created: list[dict] = []

    def sudo(self) -> _Servers:
        return self

    def with_context(self, **_kwargs) -> _Servers:
        return self

    def search(self, domain, **_kwargs) -> _Record:
        if self.record and domain == [("name", "=", self.record["name"])]:
            return self.record
        return _Record()

    def create(self, values: dict) -> None:
        self.created.append(values)


class TestMailServer(unittest.TestCase):
    def _run(
        self,
        environ: dict[str, str],
        stored: dict | None = None,
        password: str = PASSWORD,
    ):
        """
        Args:
            environ: the ``ODOO_SMTP_*`` environment of the container.
            stored: the record the deploy owns already, if any.
            password: the SMTP password the task prepends on stdin.

        Returns:
            The printed lines, the store, the stored record and the env.
        """
        record = _Record(stored or {})
        record.writes = 0
        servers = _Servers(record)
        env = mock.MagicMock(name="env")
        env.__getitem__.side_effect = {"ir.mail_server": servers}.__getitem__
        buf = io.StringIO()
        with mock.patch.dict(os.environ, environ), redirect_stdout(buf):
            runpy.run_path(
                str(SCRIPT_PATH),
                init_globals={
                    "env": env,
                    "SMTP_PASSWORD_B64": base64.b64encode(password.encode()).decode(),
                },
                run_name="__main__",
            )
        return buf.getvalue().split("\n"), servers, record, env

    def test_implicit_tls_renders_ssl_and_no_starttls(self) -> None:
        self.assertEqual(("ssl", "False"), _encryption(tls=True, start_tls=False))

    def test_negative_control_starttls_and_plain_keep_their_encryption(self) -> None:
        self.assertEqual(("starttls", "True"), _encryption(tls=True, start_tls=True))
        self.assertEqual(("none", "False"), _encryption(tls=False, start_tls=False))

    def test_a_missing_record_is_created_with_implicit_tls(self) -> None:
        lines, servers, _record, env = self._run(IMPLICIT_TLS)
        self.assertEqual(1, len(servers.created))
        created = servers.created[0]
        self.assertEqual(NAME, created["name"])
        self.assertEqual("ssl", created["smtp_encryption"])
        self.assertEqual(465, created["smtp_port"])
        self.assertFalse(created["from_filter"])
        self.assertEqual(PASSWORD, created["smtp_pass"])
        env.cr.commit.assert_called_once_with()
        self.assertIn("MAIL_SERVER_CHANGED", lines)

    def test_a_record_the_config_matches_stays_unchanged(self) -> None:
        _lines, servers, _record, _env = self._run(IMPLICIT_TLS)
        lines, servers, record, env = self._run(IMPLICIT_TLS, servers.created[0])
        self.assertEqual([], servers.created)
        self.assertEqual(0, record.writes)
        env.cr.commit.assert_not_called()
        self.assertIn("MAIL_SERVER_UNCHANGED", lines)

    def test_a_drifted_record_is_rewritten(self) -> None:
        _lines, servers, _record, _env = self._run(IMPLICIT_TLS)
        stale = dict(servers.created[0], smtp_encryption="starttls")
        lines, _servers, record, _env = self._run(IMPLICIT_TLS, stale)
        self.assertEqual("ssl", record["smtp_encryption"])
        self.assertEqual(1, record.writes)
        self.assertIn("MAIL_SERVER_CHANGED", lines)

    def test_no_smtp_auth_stores_no_login(self) -> None:
        environ = dict(IMPLICIT_TLS, ODOO_SMTP_USER="")
        _lines, servers, _record, _env = self._run(environ, password="")
        self.assertFalse(servers.created[0]["smtp_user"])
        self.assertFalse(servers.created[0]["smtp_pass"])

    def test_disabled_mail_removes_the_owned_record(self) -> None:
        _lines, servers, _record, _env = self._run(IMPLICIT_TLS)
        disabled = dict(IMPLICIT_TLS, ODOO_SMTP_ENABLED="false")
        lines, servers, record, _env = self._run(disabled, servers.created[0])
        self.assertFalse(record)
        self.assertEqual([], servers.created)
        self.assertIn("MAIL_SERVER_CHANGED", lines)

    def test_disabled_mail_without_a_record_changes_nothing(self) -> None:
        disabled = dict(IMPLICIT_TLS, ODOO_SMTP_ENABLED="false")
        lines, servers, _record, env = self._run(disabled)
        self.assertEqual([], servers.created)
        env.cr.commit.assert_not_called()
        self.assertIn("MAIL_SERVER_UNCHANGED", lines)


if __name__ == "__main__":
    unittest.main()
