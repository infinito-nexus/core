from __future__ import annotations

import json
import unittest

from ._kv_shell import HELD, KV, LOGIN, run

KEY = ("tenant", "ws/ssh")
SIGN_IN = ["none|write -field=token auth/approle/login -", f"stdin|{LOGIN}"]
SIGN_OUT = "fake-token|token revoke -self"


class TestKv(unittest.TestCase):
    def test_held_key_prints_its_json(self) -> None:
        result, _ = run((*KV, "read", *KEY), "held", LOGIN)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["data"]["data"], HELD)

    def test_missing_key_prints_nothing(self) -> None:
        result, _ = run((*KV, "read", *KEY), "missing", LOGIN)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_any_other_read_error_fails_the_read(self) -> None:
        for answer, reason in (
            ("sealed", "Vault is sealed"),
            ("denied", "permission denied"),
        ):
            with self.subTest(answer=answer):
                result, _ = run((*KV, "read", *KEY), answer, LOGIN)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_every_action_signs_in_acts_on_its_key_and_signs_out(self) -> None:
        fields = json.dumps(HELD)
        for action, lines, made in (
            ("read", (), ["fake-token|kv get -format=json -mount=tenant ws/ssh"]),
            (
                "write",
                (fields,),
                ["fake-token|kv put -mount=tenant ws/ssh -", f"stdin|{fields}"],
            ),
            ("delete", (), ["fake-token|kv metadata delete -mount=tenant ws/ssh"]),
        ):
            with self.subTest(action=action):
                result, calls = run((*KV, action, *KEY), "held", LOGIN, *lines)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls, [*SIGN_IN, *made, SIGN_OUT])

    def test_a_missing_login_never_reaches_openbao(self) -> None:
        for lines in ((), ("",)):
            with self.subTest(lines=lines):
                result, calls = run((*KV, "read", *KEY), "held", *lines)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls, [])

    def test_a_write_without_fields_stores_nothing(self) -> None:
        for lines in ((), ("",)):
            with self.subTest(lines=lines):
                result, calls = run((*KV, "write", *KEY), "held", LOGIN, *lines)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls, [*SIGN_IN, SIGN_OUT])


if __name__ == "__main__":
    unittest.main()
