# covers: roles/web-app-nextcloud/tasks/utils/subscription.yml
"""An account gets a calendar once, and a name with blanks stays one word."""

from __future__ import annotations

import shlex
import unittest

from ansible.template import Templar, trust_as_template

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

TASKS = PROJECT_ROOT / "roles/web-app-nextcloud/tasks/utils/subscription.yml"
FEED = "https://event.example/@town/feed/ics"


def subscribe(listed: str, **subscription) -> list[str] | None:
    """Render the last task of the file for one account.

    Args:
        listed: what Nextcloud prints as the calendars of the account.
        subscription: the keys of the calendar next to its address.

    Returns:
        The words handed to occ, or None when the account is left alone.
    """
    task = load_yaml_str(read_text(str(TASKS)))[-1]
    templar = Templar(
        variables={
            "NEXTCLOUD_DOCKER_EXEC_OCC": "occ",
            "nextcloud_subscription": {"url": FEED, **subscription},
            "item": {"nextcloud_subscription_account": "alice", "stdout": listed},
        }
    )
    if not templar.template(trust_as_template("{{ " + task["when"] + " }}")):
        return None
    return shlex.split(
        templar.template(trust_as_template(task["ansible.builtin.command"]))
    )


def row(address: str) -> str:
    return f"| Events | Events | P1D (default) | {address} |"


class TestSubscription(unittest.TestCase):
    def test_an_account_without_the_calendar_is_subscribed(self):
        self.assertEqual(
            subscribe("", name="Events of the town", color="#2e7d32"),
            [
                "occ",
                "dav:create-subscription",
                "alice",
                "Events of the town",
                FEED,
                "#2e7d32",
            ],
        )

    def test_without_a_color_nextcloud_takes_its_own(self):
        self.assertEqual(subscribe("", name="Events")[-1], FEED)

    def test_an_account_that_has_the_calendar_is_left_alone(self):
        self.assertIsNone(subscribe(row(FEED), name="Events"))

    def test_a_longer_address_of_another_calendar_is_not_taken_for_it(self):
        self.assertIsNotNone(subscribe(row(f"{FEED}?language=de"), name="Events"))


if __name__ == "__main__":
    unittest.main()
