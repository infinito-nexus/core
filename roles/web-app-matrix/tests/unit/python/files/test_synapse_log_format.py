from __future__ import annotations

import importlib.util
import logging
import unittest

from . import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT
    / "roles"
    / "web-app-matrix"
    / "files"
    / "python"
    / "synapse_log_format.py"
)
DOCKER_LINE_BYTES = 16384
VISITOR = "203.0.113.7"


SPEC = importlib.util.spec_from_file_location("synapse_log_format", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def line(message: str, *arguments: object, error: Exception | None = None) -> str:
    """
    Args:
        message: the text Synapse logs.
        arguments: the values it fills in.
        error: an exception the record carries.

    Returns:
        The line the formatter writes for a request of VISITOR.
    """
    record = logging.LogRecord(
        "synapse.handlers.auth",
        logging.WARNING,
        "auth.py",
        1,
        message,
        arguments,
        (type(error), error, error.__traceback__) if error else None,
    )
    record.ip_address = VISITOR
    layout = "%(levelname)s - %(ip_address)s - %(message)s"
    return MODULE.OneLineFormatter(layout).format(record)


def refused(name: str) -> str:
    return line("Failed password login for user %s", f"@{name}:matrix.example")


def broken_request(reason: str) -> None:
    raise ValueError(reason)


class TestOneLineFormatter(unittest.TestCase):
    def test_a_refused_sign_in_names_address_and_account(self) -> None:
        self.assertEqual(
            refused("bob-writer"),
            f"WARNING - {VISITOR} - Failed password login for user @bob-writer:matrix.example",
        )

    def test_a_line_break_in_a_name_writes_no_second_line(self) -> None:
        for separator in ("\n", "\r", "\r\n", "\v", "\f", "\x85", "\u2028"):
            with self.subTest(separator=separator):
                written = refused(f"evil{separator}WARNING - 192.0.2.66 - forged")
                self.assertEqual(len(written.splitlines()), 1)
                self.assertTrue(written.startswith(f"WARNING - {VISITOR} - "))

    def test_terminal_control_characters_are_escaped(self) -> None:
        self.assertTrue(refused("evil\x1b[2J\x00").isprintable())

    def test_quotes_stay_readable(self) -> None:
        self.assertIn("@ev\"il':matrix.example", refused("ev\"il'"))

    def test_no_name_reaches_the_length_at_which_docker_cuts(self) -> None:
        for name in ("A" * 20000, "\xff" * 9000, "\udcff" * 9000, "/?" * 10000):
            with self.subTest(name=name[:2]):
                written = refused(name)
                self.assertLess(len(written.encode()), DOCKER_LINE_BYTES)
                self.assertTrue(written.startswith(f"WARNING - {VISITOR} - Failed"))

    def test_a_query_string_is_left_out_of_paths_and_addresses(self) -> None:
        for target, kept in (
            ("/_matrix/client/v3/login?token=T0KEN", "/_matrix/client/v3/login"),
            ("https://matrix.example/a?b=T0KEN?c", "https://matrix.example/a"),
            ("/_synapse/client/a?x=\"&code=T0KEN'&b=T0KEN", "/_synapse/client/a"),
        ):
            with self.subTest(target=target):
                written = line('Processed request: "GET %s HTTP/1.1"', target)
                self.assertTrue(written.endswith(f'"GET {kept} HTTP/1.1"'), written)

    def test_a_password_synapse_quotes_from_a_wrong_body_is_left_out(self) -> None:
        for quoted in ("[{'password': 'a/b?S3CRET'}]", "S3\nCRET, input_type=S3CRET"):
            with self.subTest(quoted=quoted):
                written = line(
                    "%s SynapseError: 400 - %s",
                    "uri='/_matrix/client/v3/account/password'",
                    f"1 validation error [input_value={quoted}, input_type=list]",
                )
                self.assertTrue(
                    written.endswith("1 validation error [input_value=[FILTERED]"),
                    written,
                )

    def test_no_token_synapse_puts_into_its_text_is_logged(self) -> None:
        for message, secret in (
            ('"GET /_synapse/admin/v1/registration_tokens/%s HTTP/1.1"', "T0KEN"),
            ("SynapseError: 404 - No such registration token: %s", "T0KEN"),
            ("SynapseError: 400 - Token already exists: %s", "T0KEN"),
            ("Error parsing auth header '%s': not enough values", "Bearer 'T0KEN"),
        ):
            with self.subTest(message=message):
                written = line(message, secret)
                self.assertNotIn("T0KEN", written)
                self.assertIn(message.partition("%s")[0].rstrip("'"), written)

    def test_the_secret_of_an_email_check_is_left_out(self) -> None:
        written = line("Auth completed with creds: %r. Keys: %r", {"sid": "S3CRET"}, [])
        self.assertTrue(written.endswith("Auth completed with creds: [FILTERED]"))

    def test_no_name_can_hide_the_account_it_reaches(self) -> None:
        for before in (
            "*" * 20000,
            "*)(!(cn=/?))(uid=",
            "*)(!(cn= /?))(uid=",
            "*)(!(cn=input_value=))(uid=",
            "*)(!(cn=registration_tokens/))(uid=",
        ):
            for message in (
                "Attempted to login as %s but they do not exist",
                "Failed password login for user %s",
                "LDAP search returned no results for '%s'",
                "unknown 3pid identifier medium email, address %s",
            ):
                with self.subTest(before=before[:40], message=message):
                    written = line(message, f"@{before}bob-writer:matrix.example")
                    self.assertIn("bob-writer:matrix.example", written)
                    self.assertTrue(written.startswith(f"WARNING - {VISITOR} - "))
                    self.assertLess(len(written), DOCKER_LINE_BYTES)

    def test_a_question_mark_in_a_name_is_kept(self) -> None:
        self.assertIn("@bob?writer:matrix.example", refused("bob?writer"))

    def test_an_error_with_its_traceback_stays_one_line(self) -> None:
        try:
            broken_request("broken\nWARNING - 192.0.2.66 - forged")
        except ValueError as error:
            written = line("Failed handle request", error=error)
        self.assertEqual(len(written.splitlines()), 1)
        self.assertIn("in broken_request", written)
        self.assertIn("ValueError: broken", written)


if __name__ == "__main__":
    unittest.main()
