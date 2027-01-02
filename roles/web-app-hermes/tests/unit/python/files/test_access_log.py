# covers: roles/web-app-hermes/files/python/access_log.py utils/**
from __future__ import annotations

import contextlib
import importlib.util
import io
import logging
import sys
import time
import types
import unittest
import unittest.mock as mock

from utils.cache.files import PROJECT_ROOT

MODULE_PATH = PROJECT_ROOT / "roles/web-app-hermes/files/python/access_log.py"
STARTED = "[24/Dec/2026:05:32:28 +0000]"
LINE_LIMIT = 8192

redact = types.ModuleType("agent.redact")
redact.RedactingFormatter = logging.Formatter
spec = importlib.util.spec_from_file_location("hermes_access_log", MODULE_PATH)
access_log = importlib.util.module_from_spec(spec)
with mock.patch.dict(sys.modules, {"agent.redact": redact}):
    spec.loader.exec_module(access_log)


def request_fields(target: str, referer: str) -> dict:
    """Return the fields aiohttp 3 puts on the record of a request.

    Args:
        target: the request target, with its query string.
        referer: the Referer header, ``-`` when the client sent none.
    """
    return {
        "remote_address": "172.18.0.1",
        "request_start_time": STARTED,
        "first_request_line": f"GET {target} HTTP/1.1",
        "response_status": 200,
        "response_size": 525,
        "request_header": {"Referer": referer, "User-Agent": "curl/8.5.0"},
    }


class TestAccessLog(unittest.TestCase):
    def setUp(self) -> None:
        self.logger = logging.getLogger(access_log.ACCESS_LOGGER)
        self.file = io.StringIO()
        file_handler = logging.StreamHandler(self.file)
        root = logging.getLogger()
        root.addHandler(file_handler)
        self.addCleanup(root.removeHandler, file_handler)
        for name in ("handlers", "propagate", "level"):
            self.addCleanup(setattr, self.logger, name, getattr(self.logger, name))
        self.logger.setLevel(logging.INFO)

    def printed(self, *requests: tuple[str, str]) -> str:
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            access_log.register(None)
            for target, referer in requests:
                fields = request_fields(target, referer)
                raw = f"{fields['first_request_line']} {referer}"
                self.logger.info(raw, extra=fields)
        return stdout.getvalue()

    def test_a_request_leaves_one_line_with_every_field(self) -> None:
        self.assertEqual(
            f'172.18.0.1 - - {STARTED} "GET /health HTTP/1.1" 200 525 "-" "curl/8.5.0"\n',
            self.printed(("/health", "-")),
        )

    def test_the_query_strings_are_cut(self) -> None:
        line = self.printed(
            ("/v1/models?token=PLANTED1", "http://example.org/a?x=PLANTED2 b"),
            ("/v1/models#PLANTED3", "http://example.org/a#PLANTED4"),
        )
        self.assertNotIn("PLANTED", line)
        self.assertEqual(2, line.count('"GET /v1/models HTTP/1.1"'))
        self.assertEqual(2, line.count('"http://example.org/a"'))

    def test_a_quote_or_a_line_break_cannot_forge_a_field(self) -> None:
        line = self.printed(("/health", 'http://example.org/" 200 5\n"-'))
        self.assertIn(r'525 "http://example.org/\" 200 5\n\"-" "curl/8.5.0"', line)

    def test_no_client_makes_a_line_longer_than_the_supervisor_keeps(self) -> None:
        for sent in ('"', "\udcff", "\U0001f600", "a"):
            with self.subTest(sent=sent):
                line = self.printed((sent * 8000, sent * 8000))
                self.assertLess(len(line.encode()), LINE_LIMIT)
                self.assertTrue(line.endswith('" "curl/8.5.0"\n'), line[-40:])

    def test_a_refused_request_stays_below_the_same_limit(self) -> None:
        record = logging.makeLogRecord({"args": ("path='" + "é" * 40_000 + "'",)})
        access_log.cut_refused_query(record)
        self.assertLess(len(record.args[0].encode()), LINE_LIMIT)

    def test_a_record_whose_fields_were_renamed_shows_no_query(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            access_log.register(None)
            self.logger.info('"GET /v1?token=PLANTED HTTP/1.1" 200')
        self.assertEqual('"GET /v1 HTTP/1.1" 200\n', stdout.getvalue())

    def test_a_second_registration_does_not_double_the_line(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            access_log.register(None)
            access_log.register(None)
            self.logger.info("GET /health", extra=request_fields("/health", "-"))
        self.assertEqual(1, stdout.getvalue().count("\n"))

    def test_the_line_leaves_the_log_file(self) -> None:
        self.printed(("/health", "-"))
        self.assertEqual("", self.file.getvalue())

    def test_a_refused_request_loses_its_query_in_every_log(self) -> None:
        api = logging.getLogger(access_log.API_LOGGER)
        self.addCleanup(setattr, api, "filters", list(api.filters))
        self.printed()
        for path in ("'/v1/models?token=PLANTED1'", '"/v1/models?a=\'PLANTED2"'):
            api.warning("rejected: %s", f"method='GET' path={path} user_agent='curl'")
        api.warning("rejected %d requests from %s", 2, "'/v1/models'")
        self.assertEqual(
            "rejected: method='GET' path='/v1/models' user_agent='curl'\n"
            "rejected: method='GET' path=\"/v1/models\" user_agent='curl'\n"
            "rejected 2 requests from '/v1/models'\n",
            self.file.getvalue(),
        )

    def test_a_header_that_imitates_the_path_stays_as_sent(self) -> None:
        api = logging.getLogger(access_log.API_LOGGER)
        self.addCleanup(setattr, api, "filters", list(api.filters))
        self.printed()
        agent = "path='/x?a=1 it\\'s"
        api.warning("rejected: %s", f"path={'/v1?t=PLANTED'!r} user_agent={agent!r}")
        self.assertEqual(
            f"rejected: path='/v1' user_agent={agent!r}\n", self.file.getvalue()
        )

    def test_a_long_argument_does_not_hold_up_the_server(self) -> None:
        record = logging.makeLogRecord(
            {"args": ("a" * 10_000 + '="' + "b" * 10_000, "a" * 40_000)}
        )
        begun = time.perf_counter()
        access_log.cut_refused_query(record)
        self.assertLess(time.perf_counter() - begun, 1)

    def test_a_record_without_a_request_is_still_printed(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            access_log.register(None)
            self.logger.error("Error in logging")
        self.assertEqual("Error in logging\n", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
