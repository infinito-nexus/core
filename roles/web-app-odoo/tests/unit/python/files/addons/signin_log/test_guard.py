from __future__ import annotations

import importlib.util
import io
import json
import logging
import re
import unittest
from unittest.mock import patch

from ._fake_odoo import ADDON, FORMAT

LIMIT = 400
TRACEBACK_LINES = 40
FORGED = "2026-12-24 00:00:00,000 1 INFO odoo odoo.users: Login failed for login:root"
STAMPED = re.compile(r"\d{4}-\d\d-\d\d ")


def load_guard():
    spec = importlib.util.spec_from_file_location("signin_guard", ADDON / "guard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fail(message: str):
    raise ValueError(message)


class TestLineGuard(unittest.TestCase):
    def setUp(self):
        self.output = io.StringIO()
        self.address = None
        handler = logging.StreamHandler(self.output)
        handler.setFormatter(logging.Formatter(FORMAT, defaults={"dbname": "odoo"}))
        self.guard = load_guard().LineGuard(
            LIMIT, TRACEBACK_LINES, lambda: self.address
        )
        handler.addFilter(self.guard)
        loggers = logging.Manager(logging.RootLogger(logging.INFO))
        self.logger = loggers.getLogger("odoo.users")
        self.logger.addHandler(handler)

    def lines(self) -> list[str]:
        return self.output.getvalue().splitlines()

    def message(self) -> str:
        lines = self.lines()
        self.assertEqual(len(lines), 1, "one record must stay one line")
        return lines[0].partition("odoo.users: ")[2]

    def refuse(self, login: str) -> str:
        self.logger.info("Login failed for login:%s from %s", login, "192.0.2.5")
        return self.message()

    def test_an_ordinary_login_stays_as_odoo_writes_it(self):
        self.assertEqual(
            self.refuse("alice@example.test"),
            "Login failed for login:alice@example.test from 192.0.2.5",
        )

    def test_a_line_break_in_a_login_starts_no_line(self):
        for line_break in ("\n", "\r", "\r\n", "\v", "\f", "\x85", "\u2028"):
            with self.subTest(line_break=line_break):
                self.setUp()
                message = self.refuse(f"eve{line_break}{FORGED}")
                self.assertTrue(message.isascii())
                self.assertTrue(message.isprintable())

    def test_a_login_cannot_pretend_an_address(self):
        login = 'eve" from 198.51.100.1 \\'
        quoted = self.refuse(login).removeprefix("Login failed for login:")
        value, end = json.JSONDecoder().raw_decode(quoted)
        self.assertEqual(value, login)
        self.assertEqual(quoted[end:], " from 192.0.2.5")

    def test_a_long_login_keeps_the_address_and_whole_escapes(self):
        for character in ("e", '"', "\\", "\u00ff", "\U0001f600", "\x7f"):
            with self.subTest(character=character):
                self.setUp()
                message = self.refuse(character * 20000)
                self.assertLessEqual(len(message), LIMIT)
                self.assertTrue(message.endswith(" from 192.0.2.5"))
                login = message.removeprefix("Login failed for login:")
                if login.startswith('"'):
                    json.JSONDecoder().raw_decode(login)

    def test_padding_a_directory_ignores_does_not_push_the_login_out(self):
        for padding in (" ", "\t", "\u3000", "\x01", "\u200b", "\u00ad", "\u0301"):
            with self.subTest(padding=padding):
                self.setUp()
                self.assertEqual(
                    self.refuse(f"{padding * 20000}alice example{padding * 20000}"),
                    'Login failed for login:"alice example" from 192.0.2.5',
                )

    def test_a_short_login_whose_escapes_do_not_fit_is_cleaned_too(self):
        self.assertEqual(
            self.refuse("\x01" * 23 + "alice"),
            'Login failed for login:"alice" from 192.0.2.5',
        )

    def test_a_value_that_cannot_be_printed_does_not_break_the_caller(self):
        class Broken:
            def __str__(self):
                raise RuntimeError("made-up")

        self.logger.info("value %s", Broken())
        self.assertEqual("value %s", self.message())

    def test_a_guard_that_fails_writes_neither_the_text_nor_stops_the_caller(self):
        with patch.object(self.guard, "limit", None):
            try:
                fail(FORGED)
            except ValueError:
                self.logger.exception(
                    "Login failed for login:%s",
                    f"eve\n{FORGED}",
                    stack_info=True,
                    extra={"dbname": f"no\n{FORGED}"},
                )
        self.assertRegex(
            self.message(), r"^the sign-in log failed: TypeError in \w+, line \d+$"
        )

    def test_a_login_that_fits_keeps_every_character(self):
        message = self.refuse("\x01 alice\u0301  ")
        login = message.removeprefix("Login failed for login:")
        value, _ = json.JSONDecoder().raw_decode(login)
        self.assertEqual("\x01 alice\u0301  ", value)

    def test_the_address_of_the_visitor_ends_the_line_of_a_long_message(self):
        self.address = "203.0.113.9"
        self.logger.info("x" * 20000)
        self.assertLessEqual(len(self.message()), LIMIT)
        self.assertTrue(self.message().endswith(' address="203.0.113.9"'))

    def test_a_value_logged_with_repr_is_quoted_once(self):
        self.logger.info("(user %r) #%d", 'al"ice', 7)
        self.assertEqual(self.message(), '(user "al\\"ice") #7')

    def test_a_named_value_is_guarded(self):
        self.logger.info("user %(login)s", {"login": "eve\nx"})
        self.assertEqual(self.message(), 'user "eve\\nx"')

    def test_a_broken_template_is_written_and_not_raised(self):
        for template, values in (
            ('%s x - - "%s" %s', ("GET /", "200")),
            ("user %(name)s", ({"login": "alice"},)),
        ):
            with self.subTest(template=template):
                self.setUp()
                self.logger.info(template, *values)
                self.assertEqual(self.message(), template)

    def test_a_database_name_starts_no_line(self):
        self.logger.info("connected", extra={"dbname": f"no\n{FORGED}"})
        self.assertEqual(len(self.lines()), 1)

    def test_a_traceback_is_indented_so_none_of_its_lines_carries_a_time_stamp(self):
        try:
            fail(f"no such name\n{FORGED}\r{FORGED}")
        except ValueError:
            self.logger.exception("Exception during request handling.", stack_info=True)
        first, *rest = self.lines()
        self.assertRegex(first, STAMPED)
        self.assertIn(f"    {FORGED}\\r{FORGED}", rest)
        for line in rest:
            self.assertTrue(line.startswith("    "), line)


if __name__ == "__main__":
    unittest.main()
