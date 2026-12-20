# covers: tests/external/roles/test_pinned_addon_archives_available.py
from __future__ import annotations

import unittest
import unittest.mock as mock

from tests.external.roles import test_pinned_addon_archives_available as pins

ARCHIVE = "https://archive.infinito.nexus/addon.tar.gz"  # nocheck: url


def _kind(status: int) -> str:
    response = mock.Mock(status_code=status)
    with mock.patch.object(pins.requests, "get", return_value=response):
        return pins._reachable(ARCHIVE)[0]


class TestReachable(unittest.TestCase):
    def test_rate_limit_and_server_errors_stay_unverified(self) -> None:
        for status in (429, 500, 502, 503, 504):
            with self.subTest(status=status):
                self.assertEqual(_kind(status), "unverified")

    def test_missing_archive_is_gone(self) -> None:
        for status in (404, 410):
            with self.subTest(status=status):
                self.assertEqual(_kind(status), "gone")

    def test_served_archive_is_ok(self) -> None:
        for status in (200, 206):
            with self.subTest(status=status):
                self.assertEqual(_kind(status), "ok")


if __name__ == "__main__":
    unittest.main()
