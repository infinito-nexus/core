from __future__ import annotations

import unittest

from ._vault_mirror_fakes import load

KEEPASS = load("hermes_keepass_under_test", "keepass.py")


class TestFields(unittest.TestCase):
    def test_the_password_never_leaves_the_parsed_attributes(self) -> None:
        shown = KEEPASS.fields(
            "Title: agent\nUserName: agent\nPassword: placeholder\nURL: https://mail.example\n"
        )
        self.assertEqual(
            {"Title": "agent", "UserName": "agent", "URL": "https://mail.example"},
            shown,
        )

    def test_a_value_keeps_its_own_separators(self) -> None:
        self.assertEqual(
            {"Notes": "a: b: c"}, KEEPASS.fields("Notes: a: b: c\nno separator\n")
        )


class TestChanges(unittest.TestCase):
    def test_empty_values_keep_the_stored_ones(self) -> None:
        self.assertEqual([], KEEPASS.changes("", "", ""))

    def test_each_given_value_sets_its_attribute(self) -> None:
        self.assertEqual(
            ["-u", "agent", "--url", "https://mail.example", "--notes", "n"],
            KEEPASS.changes("agent", "https://mail.example", "n"),
        )


if __name__ == "__main__":
    unittest.main()
