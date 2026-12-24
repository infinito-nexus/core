# covers: roles/svc-net-matterbridge/** utils/**
from __future__ import annotations

import json
import unittest

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from ._refusal import ROLE, render

BOT = "@bridge:example.org"


def kept(chat: str, status: int, session: dict) -> bool:
    """Return whether the deploy keeps the stored token.

    Args:
        chat: ``MATTERMOST`` or ``MATRIX``.
        status: HTTP status the chat answers the token with.
        session: whose token it is, in the words of the chat.
    """
    answer = {"status": status, "content": json.dumps(session)}
    variables = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    names = (f"MATTERBRIDGE_{chat}_SESSION", f"MATTERBRIDGE_{chat}_SIGNED_IN")
    facts = {
        "MATTERBRIDGE_USER": "bridge",
        "MATTERBRIDGE_MATRIX_ID": BOT,
        "MATTERBRIDGE_MATRIX_DEVICE": "device",
        f"matterbridge_{chat.lower()}_session": answer,
    }
    for name in names:
        facts[name] = render(variables[name], facts)
    return facts[names[1]]


class TestStoredTokens(unittest.TestCase):
    def test_only_a_living_token_of_the_bot_is_kept_in_mattermost(self) -> None:
        self.assertTrue(kept("MATTERMOST", 200, {"username": "bridge"}))
        self.assertFalse(kept("MATTERMOST", 200, {"username": "old-name"}))
        self.assertFalse(kept("MATTERMOST", 401, {"message": "expired"}))

    def test_only_a_living_token_of_the_bot_is_kept_in_matrix(self) -> None:
        mine = {"user_id": BOT, "device_id": "device"}

        self.assertTrue(kept("MATRIX", 200, mine))
        self.assertFalse(kept("MATRIX", 200, {**mine, "user_id": "@a:example.org"}))
        self.assertFalse(kept("MATRIX", 200, {**mine, "device_id": "other"}))
        self.assertFalse(kept("MATRIX", 200, {"user_id": BOT}))
        self.assertFalse(kept("MATRIX", 401, {"errcode": "M_UNKNOWN_TOKEN"}))


if __name__ == "__main__":
    unittest.main()
