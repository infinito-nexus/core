# covers: tests/external/roles/test_pinned_addon_archives_available.py
from __future__ import annotations

import json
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


def _release(version: str, platform: str) -> dict[str, object]:
    return {
        "version": version,
        "rawPlatformVersionSpec": platform,
        "isNightly": False,
        "download": f"{ARCHIVE}?{version}",
    }


def _store_answer(pinned: str) -> tuple[str, str]:
    body = json.dumps(
        [
            {
                "id": "bbb",
                "releases": [
                    _release("3.1.0", ">=33 <=34"),
                    _release("3.0.0", ">=31 <=32"),
                    _release("2.0.0", ">=33 <=34"),
                ],
            }
        ]
    )
    with mock.patch.object(pins, "_reachable", side_effect=lambda url: ("ok", url)):
        return pins._store_answer(body, "bbb", 34, pinned)


class TestStoreAnswer(unittest.TestCase):
    def test_a_listed_pin_is_fetched_itself(self) -> None:
        self.assertEqual(_store_answer("2.0.0"), ("ok", f"{ARCHIVE}?2.0.0"))

    def test_a_dropped_pin_is_answered_by_the_newest_release_of_its_major(self) -> None:
        self.assertEqual(_store_answer("3.0.5"), ("ok", f"{ARCHIVE}?3.1.0"))

    def test_a_listed_pin_for_another_server_fails_despite_a_newer_release(
        self,
    ) -> None:
        self.assertEqual(_store_answer("3.0.0")[0], "gone")

    def test_a_dropped_pin_without_a_newer_release_of_its_major_fails(self) -> None:
        self.assertEqual(_store_answer("2.1.0")[0], "gone")

    def test_an_entry_without_its_fields_stays_unverified(self) -> None:
        self.assertEqual(
            pins._store_answer('[{"id": "bbb"}]', "bbb", 34, "3.0.0")[0], "unverified"
        )


if __name__ == "__main__":
    unittest.main()
