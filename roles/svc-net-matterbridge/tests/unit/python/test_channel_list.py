# covers: roles/svc-net-matterbridge/** utils/**
from __future__ import annotations

import unittest

from ._refusal import first_refusal

VALIDATE = "01_validate.yml"
BOT = "a-bot"
PAIR = {"mattermost": "town-square", "matrix": "lobby"}


def refusal(channels: object, deployed: bool, user: str) -> str:
    """Return the message the deploy stops with, or an empty string when it goes on.

    Args:
        channels: the value of ``services.matterbridge.channels``.
        deployed: whether both chats are deployed on the host.
        user: name of the bot account.
    """
    return first_refusal(
        VALIDATE,
        {
            "MATTERBRIDGE_USER": user,
            "MATTERBRIDGE_CHANNELS": channels,
            "MATTERBRIDGE_CHATS_DEPLOYED": deployed,
            "MATTERBRIDGE_MATTERMOST_TEAM": "main",
        },
    )


class TestChannelList(unittest.TestCase):
    def test_good_lists_pass(self) -> None:
        for name, channels in (
            ("empty", []),
            ("one pair", [PAIR]),
            ("two pairs", [PAIR, {"mattermost": "dev_2", "matrix": "dev.2"}]),
        ):
            with self.subTest(name):
                self.assertEqual(refusal(channels, True, BOT), "")

    def test_a_bot_name_a_person_could_have_is_refused(self) -> None:
        for name in ("bridge", "Channel-bot", "bot-", "-bot", "a-bot\n", "a bot"):
            with self.subTest(name):
                self.assertIn("cannot be called", refusal([], True, name))
        self.assertEqual(refusal([], True, "channel-bot-2"), "")

    def test_a_value_that_is_no_list_is_refused(self) -> None:
        for channels in ("town-square", PAIR, 3):
            with self.subTest(channels=channels):
                self.assertIn("must be a list", refusal(channels, True, BOT))

    def test_an_entry_that_is_no_pair_is_refused_and_named(self) -> None:
        for name, entry in (
            ("text", "town-square"),
            ("one chat", {"mattermost": "town-square"}),
            ("unknown key", {**PAIR, "slack": "general"}),
            ("number", {**PAIR, "matrix": 5}),
            ("empty name", {**PAIR, "matrix": ""}),
            ("whole address", {**PAIR, "matrix": "#lobby:example.org"}),
            ("foreign server", {**PAIR, "matrix": "lobby:example.org"}),
            ("display name", {**PAIR, "mattermost": "Town Square"}),
            ("direct message", {**PAIR, "mattermost": "a1b2__c3d4"}),
            ("second line", {**PAIR, "mattermost": "town\nsquare"}),
            ("line at the end", {**PAIR, "matrix": "lobby\n"}),
        ):
            with self.subTest(name):
                self.assertIn("is no channel pair", refusal([PAIR, entry], True, BOT))

    def test_a_channel_in_two_pairs_is_refused(self) -> None:
        for chat in PAIR:
            with self.subTest(chat):
                other = {"mattermost": "dev", "matrix": "dev", chat: PAIR[chat]}
                self.assertIn(
                    "names a channel twice", refusal([PAIR, other], True, BOT)
                )

    def test_pairs_need_both_chats_and_an_empty_list_needs_none(self) -> None:
        self.assertIn("must both be deployed", refusal([PAIR], False, BOT))
        self.assertEqual(refusal([], False, BOT), "")


if __name__ == "__main__":
    unittest.main()
