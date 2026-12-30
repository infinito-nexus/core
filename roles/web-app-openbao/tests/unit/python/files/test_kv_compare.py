from __future__ import annotations

import contextlib
import io
import json
import runpy
import unittest
from unittest.mock import patch

from utils.cache.files import PROJECT_ROOT

KV_COMPARE = PROJECT_ROOT / "roles/web-app-openbao/files/python/kv_compare.py"
HELD = {"token_id": "t-1", "secret": "s-held-5c2e"}


def compare(want: dict, answer: str) -> dict:
    """
    Args:
        want: the wanted fields of the key.
        answer: what ``bao kv get -format=json`` printed for it, empty for no version.

    Returns:
        The verdict the program printed.
    """
    printed = io.StringIO()
    with (
        patch("sys.stdin", io.StringIO(f"{json.dumps(want)}\n{answer}")),
        contextlib.redirect_stdout(printed),
    ):
        runpy.run_path(str(KV_COMPARE))
    return json.loads(printed.getvalue())


class TestKvCompare(unittest.TestCase):
    def test_the_held_fields_match_the_wanted_ones(self) -> None:
        answer = json.dumps({"data": {"data": HELD}})
        self.assertEqual(compare(HELD, answer), {"held": True, "same": True})

    def test_other_held_fields_differ(self) -> None:
        answer = json.dumps({"data": {"data": {**HELD, "secret": "s-new-91ab"}}})
        self.assertEqual(compare(HELD, answer), {"held": True, "same": False})

    def test_a_key_without_a_version_holds_nothing(self) -> None:
        self.assertEqual(compare(HELD, ""), {"held": False, "same": False})
        self.assertEqual(compare({}, "\n"), {"held": False, "same": True})

    def test_a_deleted_version_without_data_holds_nothing(self) -> None:
        answer = json.dumps({"data": {"data": None}})
        self.assertEqual(compare(HELD, answer), {"held": False, "same": False})


if __name__ == "__main__":
    unittest.main()
