# covers: roles/web-app-matrix/templates/synapse.log.config.j2 roles/web-app-matrix/files/python/synapse_log_format.py roles/web-app-matrix/meta/services.yml
from __future__ import annotations

import contextlib
import io
import logging
import logging.config
import sys
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-matrix"
MODULE = "synapse_log_format"
VISITOR = "203.0.113.7"
ACCESS = "synapse.access.http.8008"
SERVER = "synapse.http.server"
LDAP = "ldap_auth_provider"
REQUEST = {"request": "POST-1", "ip_address": VISITOR}


def default_level() -> str:
    """
    Returns:
        The log level the role declares for Synapse, as the log config gets it.
    """
    services = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
    return services["synapse"]["log_level"].upper()


def log_config(level: str) -> dict:
    """
    Args:
        level: value of ``MATRIX_SYNAPSE_LOG_LEVEL``.
    """
    return load_yaml_str(
        Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        .from_string(read_text(str(ROLE / "templates" / "synapse.log.config.j2")))
        .render(MATRIX_SYNAPSE_LOG_LEVEL=level)
    )


class TestSynapseLogConfig(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(sys.modules.pop, MODULE, None)
        sys.path.insert(0, str(ROLE / "files" / "python"))
        self.addCleanup(sys.path.pop, 0)
        for name in ("", *log_config("INFO")["loggers"]):
            changed = logging.getLogger(name)
            self.addCleanup(changed.setLevel, changed.level)
            self.addCleanup(setattr, changed, "handlers", changed.handlers[:])
            self.addCleanup(setattr, changed, "propagate", changed.propagate)
        logging.getLogger(LDAP).disabled = False
        self.console = io.StringIO()
        self.load(default_level())

    def load(self, level: str) -> None:
        """
        Args:
            level: value of ``MATRIX_SYNAPSE_LOG_LEVEL``.
        """
        with contextlib.redirect_stderr(self.console):
            logging.config.dictConfig(log_config(level))

    def lines(self) -> list[str]:
        return self.console.getvalue().splitlines()

    def request(self, line: str) -> None:
        """
        Args:
            line: method and path of a request Synapse answered.
        """
        logging.getLogger(ACCESS).info(
            '%s - 8008 - {%s} Processed request: 2B 200 "%s HTTP/1.1" "lab-client"',
            VISITOR,
            "@ada-admin:matrix.example",
            line,
            extra=REQUEST,
        )

    def test_a_refused_sign_in_is_one_line_with_address_and_account(self) -> None:
        logging.getLogger("synapse.handlers.auth").warning(
            "Failed password login for user %s",
            "@bob-writer:matrix.example",
            extra=REQUEST,
        )
        (written,) = self.lines()
        self.assertIn(f" - {VISITOR} - ", written)
        self.assertIn("@bob-writer:matrix.example", written)

    def test_an_accepted_sign_in_and_a_deleted_account_are_logged(self) -> None:
        for name, message in (
            ("auth", "Logging in user %s on device LAB"),
            ("deactivate_account", "@ada-admin:matrix.example requested %s"),
        ):
            logging.getLogger(f"synapse.handlers.{name}").info(
                message, "@bob-writer:matrix.example", extra=REQUEST
            )
        self.assertEqual(len(self.lines()), 2)

    def test_a_line_break_in_a_name_writes_no_second_line(self) -> None:
        logging.getLogger("synapse.handlers.auth").warning(
            "Failed password login for user %s",
            "@evil\n2026-12-24 - forged:matrix.example",
            extra=REQUEST,
        )
        self.assertEqual(len(self.lines()), 1)

    def test_the_directory_provider_names_the_account_but_no_address(self) -> None:
        logging.getLogger(LDAP).info(
            "Binding against LDAP failed for '%s' failed: %s",
            "uid=bob-writer",
            "invalidCredentials",
            extra={"request": "sentinel"},
        )
        (written,) = self.lines()
        self.assertIn(" - sentinel - - - ", written)
        self.assertIn("uid=bob-writer", written)

    def test_requests_that_change_accounts_are_logged(self) -> None:
        for line in (
            "PUT /_synapse/admin/v1/users/@bob-writer:matrix.example/admin",
            "POST /_matrix/client/v3/login",
            "POST /_matrix/client/api/v1/login",
            "POST /_matrix/client/r0/register",
            "POST /_matrix/client/v3/account/password",
            "POST /_matrix/client/v3/account/deactivate",
        ):
            with self.subTest(line=line):
                before = len(self.lines())
                self.request(line)
                self.assertEqual(len(self.lines()), before + 1)
                self.assertIn(line, self.lines()[-1])

    def test_nobody_can_read_from_the_log_who_used_which_room(self) -> None:
        room = "/_matrix/client/v3/rooms/!lab:matrix.example"
        self.request(f"PUT {room}/send/m.room.message/1")
        self.request("GET /_matrix/client/v3/sync")
        self.request("GET /_matrix/client/v3/account/whoami")
        logging.getLogger(SERVER).info(
            "%s SynapseError: 404 - Event not found.", room, extra=REQUEST
        )
        logging.getLogger("synapse.handlers.message").info(
            "Sending in %s", room, extra=REQUEST
        )
        self.assertEqual(self.lines(), [])

    def test_a_refused_token_and_a_failed_request_are_logged(self) -> None:
        room = "/_matrix/client/v3/rooms/!lab:matrix.example"
        server = logging.getLogger(SERVER)
        server.info("%s SynapseError: 401 - Invalid token", room, extra=REQUEST)
        server.error("Failed handle request via %s", "Room", extra=REQUEST)
        self.assertEqual(len(self.lines()), 2)

    def test_a_record_outside_a_request_is_logged_without_an_address(self) -> None:
        logging.getLogger("synapse.app").warning("started", extra={"request": "main"})
        (written,) = self.lines()
        self.assertTrue(written.endswith(" - main - - - started"), written)

    def test_a_broken_request_body_is_not_logged(self) -> None:
        logging.getLogger("synapse.http.servlet").warning(
            "Unable to parse JSON from POST /login response: %s (%s)",
            "Expecting value",
            b'{"password": "B0DY", not json',
            extra=REQUEST,
        )
        self.assertEqual(self.lines(), [])

    def test_the_debug_switch_prints_no_token_and_no_room_request(self) -> None:
        self.load("DEBUG")
        for name, message in (
            ("storage.SQL", "[SQL values] {add_access_token} %s"),
            ("handlers.oidc", "Successfully obtained OAuth2 token data: %r"),
            ("http.client", "post_urlencoded_get_json args: %s"),
            ("handlers.ui_auth.checkers", "Getting validated threepid: %r"),
            ("handlers.identity", "id.example reported non-validated threepid: %s"),
            ("handlers.sso", "Recorded registration session id %s"),
        ):
            logging.getLogger(f"synapse.{name}").info(message, "T0KEN", extra=REQUEST)
        self.request("GET /_matrix/client/v3/sync")
        logging.getLogger("synapse.app").debug("reached", extra=REQUEST)
        (written,) = self.lines()
        self.assertTrue(written.endswith("reached"), written)


if __name__ == "__main__":
    unittest.main()
