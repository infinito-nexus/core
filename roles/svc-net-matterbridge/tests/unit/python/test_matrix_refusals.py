# covers: roles/svc-net-matterbridge/** utils/**
from __future__ import annotations

import json
import unittest

from ._refusal import first_refusal

ADDRESS = "#board:example.org"
BRIDGE = "@bridge:example.org"
ROOM = "!board:example.org"


def account_refusal(status: int, account: dict) -> str:
    """Return why the deploy does not take the account, or an empty string.

    Args:
        status: HTTP status of the account search.
        account: the account the search found.
    """
    return first_refusal(
        "utils/matrix/refuse_person.yml",
        {
            "MATTERBRIDGE_MATRIX_ID": BRIDGE,
            "MATTERBRIDGE_MATRIX_ACCOUNT": account,
            "matterbridge_matrix_account": {"status": status},
        },
    )


def room_refusal(joined: int, encryption: int, rooms: tuple[str, ...] = ()) -> str:
    """Return why the deploy does not use the room, or an empty string.

    Args:
        joined: HTTP status of the attempt to join.
        encryption: HTTP status of the question for the encryption of the room.
        rooms: the rooms the pairs before this one use.
    """
    return first_refusal(
        "utils/matrix/room.yml",
        {
            "MATTERBRIDGE_MATRIX_ID": BRIDGE,
            "matterbridge_room_address": ADDRESS,
            "matterbridge_matrix_joined": {
                "status": joined,
                "content": json.dumps({"room_id": ROOM}),
            },
            "matterbridge_matrix_rooms": list(rooms),
            "matterbridge_matrix_encryption": {"status": encryption},
        },
    )


class TestMatrixRefusals(unittest.TestCase):
    def test_the_account_of_a_person_is_never_turned_into_the_bot(self) -> None:
        for user_type in (None, "support"):
            with self.subTest(user_type=user_type):
                self.assertIn(
                    f"{BRIDGE} is not the bot of this role",
                    account_refusal(200, {"user_type": user_type}),
                )

    def test_the_bot_and_a_missing_account_are_taken(self) -> None:
        self.assertEqual(account_refusal(200, {"user_type": "bot"}), "")
        self.assertEqual(account_refusal(404, {}), "")

    def test_a_room_that_did_not_invite_the_bot_is_refused(self) -> None:
        self.assertIn(f"enter {ADDRESS}. Invite {BRIDGE}", room_refusal(403, 404))

    def test_an_encrypted_room_is_refused(self) -> None:
        self.assertIn(f"{ADDRESS} is encrypted", room_refusal(200, 200))

    def test_a_second_address_of_one_room_is_refused(self) -> None:
        self.assertIn(
            f"{ADDRESS} is another address", room_refusal(200, 404, (ROOM,))
        )

    def test_an_open_room_is_used(self) -> None:
        self.assertEqual(room_refusal(200, 404), "")


if __name__ == "__main__":
    unittest.main()
