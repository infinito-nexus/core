from __future__ import annotations

import importlib.util
import unittest

from ansible.errors import AnsibleError

from plugins.filter.reserved_users import (
    directory_users,
    non_reserved_users,
    reserved_usernames,
)
from utils.cache.files import PROJECT_ROOT
from utils.cache.users import get_merged_users

SPEC = importlib.util.spec_from_file_location(
    "peertube_upload_accounts",
    PROJECT_ROOT / "roles/web-app-peertube/lookup_plugins/peertube_upload_accounts.py",
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

PINNED = "pinned-password"
ENTRY = {"user": "films", "channel": "platform_films", "storage": "20G"}
FILMS = {"username": "films", "accounts": []}


def resolved(entries: list, **inventory: dict) -> dict:
    """
    Args:
        entries: the list ``services.peertube.uploaders``.
        inventory: the ``users`` mapping of the inventory; ``films`` always holds FILMS.
    """
    inventory = {**inventory, "films": {**FILMS, **inventory.get("films", {})}}
    users = get_merged_users(variables={"users": inventory, "DOMAIN_PRIMARY": "x.test"})
    return MODULE.resolve(entries, users, inventory)


class TestAccounts(unittest.TestCase):
    def test_an_entry_is_joined_with_its_user(self) -> None:
        outcome = resolved([ENTRY], films={"password": PINNED})
        self.assertEqual(outcome["problems"], [])
        self.assertEqual(
            outcome["accounts"],
            [
                {
                    "key": "films",
                    "username": "films",
                    "email": "films@x.test",
                    "password": PINNED,
                    "channel": "platform_films",
                    "quota": 20 * 1024**3,
                }
            ],
        )

    def test_a_user_only_the_inventory_declares_is_enough(self) -> None:
        clips = {"username": "clips", "accounts": [], "password": PINNED}
        outcome = resolved([{**ENTRY, "user": "clips"}], clips=clips)
        self.assertEqual([a["username"] for a in outcome["accounts"]], ["clips"])

    def test_an_empty_list_names_nobody(self) -> None:
        self.assertEqual(resolved([]), {"accounts": [], "problems": []})

    def test_the_lookup_refuses_a_value_that_is_no_list(self) -> None:
        with self.assertRaises(AnsibleError):
            MODULE.LookupModule().run([{"user": "films"}], variables={})


class TestProblems(unittest.TestCase):
    def assert_refused(self, reason: str, entries: list, **inventory: dict) -> None:
        outcome = resolved(entries, **inventory)
        self.assertEqual(len(outcome["problems"]), 1, outcome)
        self.assertIn(reason, outcome["problems"][0])
        self.assertNotIn(PINNED, outcome["problems"][0])

    def test_a_password_the_inventory_does_not_pin(self) -> None:
        for films in ({}, {"password": ""}, {"email": "films@x.test"}):
            with self.subTest(films=films):
                self.assert_refused(
                    "users.films has no pinned password", [ENTRY], films=films
                )
        self.assert_refused("users.films has no pinned password", [ENTRY])

    def test_a_pinned_password_that_renders_empty(self) -> None:
        users = {"films": {**FILMS, "password": ""}}
        pinned = {"films": {"password": "{{ lookup('env', 'UNSET') }}"}}
        self.assertEqual(
            MODULE.resolve([ENTRY], users, pinned)["problems"],
            ["users.films has no pinned password"],
        )

    def test_a_user_with_an_account_of_the_platform(self) -> None:
        for accounts in (["identity"], ["mailbox"], ["directory"]):
            with self.subTest(accounts=accounts):
                films = {"password": PINNED, "accounts": accounts}
                self.assert_refused(
                    "users.films lists an account of the platform",
                    [ENTRY],
                    films=films,
                )

    def test_a_user_of_the_inventory_that_leaves_the_accounts_out(self) -> None:
        clips = {"username": "clips", "password": PINNED}
        self.assert_refused(
            "users.clips lists an account of the platform",
            [{**ENTRY, "user": "clips"}],
            clips=clips,
        )

    def test_the_administrator_of_the_platform(self) -> None:
        self.assert_refused(
            "users.administrator lists an account of the platform",
            [{**ENTRY, "user": "administrator"}],
            administrator={"password": PINNED},
        )

    def test_a_key_without_a_user(self) -> None:
        self.assert_refused("no entry users.clips", [{**ENTRY, "user": "clips"}])

    def test_a_username_that_is_missing_or_a_number(self) -> None:
        for username in ({}, {"username": 2026}):
            with self.subTest(username=username):
                self.assert_refused(
                    "users.clips needs a username that is text",
                    [{**ENTRY, "user": "clips"}],
                    clips={"accounts": [], "password": PINNED, **username},
                )

    def test_a_password_that_is_the_schema_of_one(self) -> None:
        self.assert_refused(
            "the password of users.films is no text",
            [ENTRY],
            films={"password": {"algorithm": "strong_password"}},
        )

    def test_a_password_below_eight_characters(self) -> None:
        self.assert_refused(
            "the password of users.films is shorter",
            [ENTRY],
            films={"password": "x" * 7},
        )

    def test_a_whole_user_in_place_of_a_name_is_never_printed(self) -> None:
        user = {"username": "films", "password": PINNED}
        for field in ("user", "channel"):
            with self.subTest(field=field):
                self.assert_refused(
                    "upload account 1 needs a user and a channel that are text",
                    [{**ENTRY, field: user}],
                    films={"password": PINNED},
                )

    def test_a_password_peertube_would_refuse_at_every_sign_in(self) -> None:
        for password in ("x" * 51, "\N{SNOWMAN}" * 25):
            with self.subTest(length=len(password)):
                self.assert_refused(
                    "the password of users.films is longer",
                    [ENTRY],
                    films={"password": password},
                )

    def test_a_limit_that_is_none(self) -> None:
        for storage in ("much", "0", -1):
            with self.subTest(storage=storage):
                self.assert_refused(
                    "films needs a storage limit",
                    [{**ENTRY, "storage": storage}],
                    films={"password": PINNED},
                )

    def test_an_entry_that_misses_or_adds_a_field(self) -> None:
        for entry in ({"user": "films"}, {**ENTRY, "password": PINNED}, list(ENTRY)):
            with self.subTest(entry=entry):
                self.assert_refused(
                    "upload account 1 needs exactly the fields",
                    [entry],
                    films={"password": PINNED},
                )

    def test_a_username_that_is_listed_twice(self) -> None:
        clips = {"username": "films", "accounts": [], "password": PINNED}
        for key in ("films", "clips"):
            with self.subTest(key=key):
                self.assert_refused(
                    f"{key} names a username the list already holds",
                    [ENTRY, {**ENTRY, "user": key}],
                    films={"password": PINNED},
                    clips=clips,
                )


class TestPlatformKnowsNoUploadAccount(unittest.TestCase):
    def test_the_declared_user_reaches_no_directory_and_stays_reserved(self) -> None:
        users = get_merged_users(
            variables={"users": {"films": FILMS}, "DOMAIN_PRIMARY": "x.test"}
        )
        self.assertIn("films", users)
        self.assertNotIn("films", directory_users(users))
        self.assertNotIn("films", non_reserved_users(users))
        self.assertIn("films", reserved_usernames(users))


if __name__ == "__main__":
    unittest.main()
