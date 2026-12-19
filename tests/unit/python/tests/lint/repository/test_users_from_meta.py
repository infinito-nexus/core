# covers: tests/lint/repository/test_users_from_meta.py
from __future__ import annotations

import unittest

from tests.lint.repository import test_users_from_meta as lint

ROLE = "web-app-foo"


class TestRolePrefixedKeys(unittest.TestCase):
    def test_a_key_starting_with_the_role_id_is_reported(self) -> None:
        text = f"{ROLE}-www-data: {{}}\n{ROLE}: {{}}\nwww-data: {{}}\n"
        self.assertEqual(
            [f"{ROLE}-www-data", ROLE], lint.role_prefixed_keys(ROLE, text)
        )

    def test_a_key_naming_the_role_later_is_accepted(self) -> None:
        text = f"mcp-{ROLE}: {{}}\n{ROLE}x: {{}}\n"
        self.assertEqual([], lint.role_prefixed_keys(ROLE, text))

    def test_a_marked_key_is_accepted(self) -> None:
        for text in (
            f"{ROLE}-x: {{}} # nocheck: users-key-role-prefix only coincides\n",
            f"# nocheck: users-key-role-prefix only coincides\n{ROLE}-x: {{}}\n",
        ):
            with self.subTest(text=text):
                self.assertEqual([], lint.role_prefixed_keys(ROLE, text))

    def test_a_marker_for_another_rule_is_no_exemption(self) -> None:
        text = f"{ROLE}-x: {{}} # nocheck: users-from-meta\n"
        self.assertEqual([f"{ROLE}-x"], lint.role_prefixed_keys(ROLE, text))


if __name__ == "__main__":
    unittest.main()
