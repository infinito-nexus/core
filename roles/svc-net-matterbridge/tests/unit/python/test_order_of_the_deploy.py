# covers: roles/svc-net-matterbridge/** utils/**
from __future__ import annotations

import unittest

from ._refusal import reached

ACCOUNTS = ("utils/mattermost/bot.yml", "utils/matrix/account.yml")


def deploy(signed_in: bool) -> list[str]:
    """Return the task files a deploy with one pair runs, in their order.

    Args:
        signed_in: whether the stored tokens of the bridge work in both chats.
    """
    return reached(
        "00_core.yml",
        {
            "IS_STACK_HOST": True,
            "MATTERBRIDGE_CHANNELS": [{"mattermost": "board", "matrix": "board"}],
            "MATTERBRIDGE_MATRIX_FLAVOR": "ansible",
            "MATTERBRIDGE_MATRIX_SIGNED_IN": signed_in,
            "MATTERBRIDGE_MATTERMOST_SIGNED_IN": signed_in,
            "matterbridge_matrix_room": {"status": 200},
            "matterbridge_matrix_encryption": {"status": 404},
        },
    )


class TestOrderOfTheDeploy(unittest.TestCase):
    def test_the_deploy_looks_for_people_in_both_chats_before_it_writes(self) -> None:
        files = deploy(signed_in=False)
        looks = ("utils/mattermost/look.yml", "utils/matrix/refuse_person.yml")

        self.assertLess(
            max(files.index(look) for look in looks),
            min(files.index(account) for account in ACCOUNTS),
        )

    def test_accounts_that_work_are_left_alone(self) -> None:
        self.assertTrue(set(ACCOUNTS).isdisjoint(deploy(signed_in=True)))


if __name__ == "__main__":
    unittest.main()
