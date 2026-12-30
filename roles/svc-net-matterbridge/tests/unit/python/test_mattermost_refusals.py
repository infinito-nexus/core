# covers: roles/svc-net-matterbridge/** utils/**
from __future__ import annotations

import json
import unittest

from ._refusal import first_refusal


def account_refusal(code: int, account: dict) -> str:
    """Return why the deploy does not take the account, or an empty string.

    Args:
        code: exit code of the account search.
        account: the account the search found.
    """
    return first_refusal(
        "utils/mattermost/look.yml",
        {
            "MATTERBRIDGE_USER": "bridge",
            "matterbridge_mattermost_account": {
                "rc": code,
                "stdout": json.dumps(account) if account else "",
            },
        },
    )


def rights_refusal(account: dict) -> str:
    """Return why the deploy does not use the bot, or an empty string.

    Args:
        account: the account as Mattermost shows it to the bot.
    """
    return first_refusal(
        "03_mattermost.yml",
        {
            "MATTERBRIDGE_USER": "bridge",
            "matterbridge_mattermost_bot": {"content": json.dumps(account)},
        },
    )


def channel_refusal(status: int, created: dict) -> str:
    """Return why the deploy does not use the channel, or an empty string.

    Args:
        status: HTTP status the bot gets for the channel.
        created: result of the attempt to create it.
    """
    return first_refusal(
        "utils/mattermost/channel.yml",
        {
            "MATTERBRIDGE_USER": "bridge",
            "matterbridge_channel": "board",
            "matterbridge_mattermost_channel": {"status": status},
            "matterbridge_mattermost_created": created,
        },
    )


class TestMattermostRefusals(unittest.TestCase):
    def test_the_account_of_a_person_is_never_turned_into_the_bot(self) -> None:
        self.assertIn(
            "bridge is not the bot of this role",
            account_refusal(0, {"email": "person@example.org"}),
        )

    def test_the_bot_and_a_free_name_are_taken(self) -> None:
        self.assertEqual(account_refusal(1, {}), "")
        self.assertEqual(account_refusal(0, {"is_bot": True}), "")

    def test_a_bot_with_more_rights_than_a_member_is_refused(self) -> None:
        member = {"is_bot": True, "roles": "system_user"}
        administrator = {"is_bot": True, "roles": "system_admin system_user"}
        person = {"is_bot": False, "roles": "system_user"}

        self.assertEqual(rights_refusal(member), "")
        self.assertIn("system_admin system_user", rights_refusal(administrator))
        self.assertIn("must be a bot", rights_refusal(person))

    def test_a_closed_channel_is_refused_and_named(self) -> None:
        refused = channel_refusal(404, {"rc": 1, "stderr": "name already exists"})

        self.assertIn("may not enter the Mattermost channel board", refused)
        self.assertIn("name already exists", refused)

    def test_an_open_and_a_new_channel_are_used(self) -> None:
        self.assertEqual(channel_refusal(200, {"skipped": True}), "")
        self.assertEqual(channel_refusal(404, {"rc": 0, "stderr": ""}), "")


if __name__ == "__main__":
    unittest.main()
