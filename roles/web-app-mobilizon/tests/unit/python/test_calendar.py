# covers: roles/web-app-mobilizon/tasks/04_calendar.yml
"""Every group hands its own feed to Nextcloud, and a calendar without a group is refused."""

from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

TASKS = PROJECT_ROOT / "roles/web-app-mobilizon/tasks/04_calendar.yml"
SETTINGS = "services.nextcloud.calendar"


def evaluate(expression: str, groups: list[dict], **variables):
    """Args:
        expression: a Jinja expression of the task file, without its braces.
        groups: the groups of the inventory.
        variables: further variables of the task.

    Returns:
        What the expression yields.
    """
    answers = {
        ("config", "web-app-mobilizon", f"{SETTINGS}.groups"): groups,
        ("tls", "web-app-mobilizon", "url.origin"): "https://event.example",
    }
    environment = Environment(  # noqa: S701 - compiles expressions of a task file, renders no markup
        undefined=StrictUndefined
    )
    environment.globals["lookup"] = lambda *words: answers[words]
    environment.filters["combine"] = lambda left, right: {**left, **right}
    return environment.compile_expression(expression)(**variables)


class TestCalendar(unittest.TestCase):
    def setUp(self):
        self.refuse, self.subscribe = load_yaml_str(read_text(str(TASKS)))

    def test_a_calendar_without_a_group_is_refused(self):
        condition = self.refuse["ansible.builtin.assert"]["that"]
        self.assertFalse(evaluate(condition, []))
        self.assertTrue(evaluate(condition, [{"group": "town"}]))

    def test_every_group_hands_over_its_own_feed_and_its_settings(self):
        expression = self.subscribe["vars"]["nextcloud_subscription"].strip()[2:-2]
        groups = [
            {"group": "town", "name": "Town", "accounts": ["alice"]},
            {"group": "village", "name": "Village", "accounts": ["alice", "bob"]},
        ]
        handed = [
            evaluate(expression, groups, mobilizon_calendar_group=group)
            for group in groups
        ]
        self.assertEqual(
            handed,
            [
                {**groups[0], "url": "https://event.example/@town/feed/ics"},
                {**groups[1], "url": "https://event.example/@village/feed/ics"},
            ],
        )


if __name__ == "__main__":
    unittest.main()
