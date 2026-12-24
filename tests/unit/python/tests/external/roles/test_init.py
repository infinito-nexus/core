# covers: tests/external/roles/__init__.py
from __future__ import annotations

import contextlib
import io
import unittest
import unittest.mock as mock

import requests

from tests.external import roles
from utils.roles.mapping import ROLE_FILE_DEFAULTS_MAIN


def _fetch(status: int) -> str:
    response = requests.Response()
    response.status_code = status
    response.encoding = "utf-8"
    response.raw = io.BytesIO(b"tag: v1")
    with (
        mock.patch.object(roles.requests, "get", return_value=response),
        contextlib.redirect_stdout(io.StringIO()),
    ):
        return roles.fetch_mdad_file(unittest.TestCase(), ROLE_FILE_DEFAULTS_MAIN)


class TestFetchMdadFile(unittest.TestCase):
    def test_rate_limit_and_server_errors_skip(self) -> None:
        for status in (429, 500, 502, 503, 504):
            with self.subTest(status=status), self.assertRaises(unittest.SkipTest):
                _fetch(status)

    def test_a_missing_file_fails(self) -> None:
        for status in (403, 404, 410):
            with self.subTest(status=status), self.assertRaises(AssertionError):
                _fetch(status)

    def test_a_served_file_is_read(self) -> None:
        self.assertEqual(_fetch(200), "tag: v1")


if __name__ == "__main__":
    unittest.main()
