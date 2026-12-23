from __future__ import annotations

import json
import subprocess
import sys
import unittest

from utils.cache.files import read_text

from . import PROJECT_ROOT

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
    result = subprocess.run(
        [sys.executable, "-c", read_text(str(KV_COMPARE))],
        input=f"{json.dumps(want)}\n{answer}",
        capture_output=True,
        check=True,
        text=True,
        timeout=60,
    )
    return json.loads(result.stdout)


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
