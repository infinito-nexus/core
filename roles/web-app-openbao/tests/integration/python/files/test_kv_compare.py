from __future__ import annotations

import json
import shlex
import unittest

from utils.cache.files import read_text

from . import PROJECT_ROOT
from ._kv_shell import HELD, KV, LOGIN, SHELL, run

PROGRAM = PROJECT_ROOT / "roles/web-app-openbao/files/python/kv_compare.py"
READ = (
    "sh",
    "-c",
    read_text(str(SHELL / "kv-compare.sh")),
    "openbao-kv-compare",
    "tenant",
    "ws/ssh",
    *KV,
)
COMPARE = (
    "sh",
    "-c",
    f"{shlex.join(READ)} | {shlex.join(('python3', '-c', read_text(str(PROGRAM))))}",
)


class TestKvCompare(unittest.TestCase):
    def test_the_verdict_names_what_the_key_holds(self) -> None:
        for want, answer, verdict in (
            (HELD, "held", {"held": True, "same": True}),
            ({**HELD, "secret": "s-new-91ab"}, "held", {"held": True, "same": False}),
            (HELD, "missing", {"held": False, "same": False}),
        ):
            with self.subTest(answer=answer, verdict=verdict):
                result, calls = run(COMPARE, answer, LOGIN, json.dumps(want))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), verdict)
                self.assertIn(
                    "fake-token|kv get -format=json -mount=tenant ws/ssh", calls
                )

    def test_a_failed_read_gives_no_verdict(self) -> None:
        result, _ = run(COMPARE, "sealed", LOGIN, json.dumps(HELD))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_a_missing_line_stops_it_before_the_login(self) -> None:
        for lines in ((LOGIN,), (LOGIN, ""), ("", json.dumps(HELD))):
            with self.subTest(lines=lines):
                result, calls = run(COMPARE, "held", *lines)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
