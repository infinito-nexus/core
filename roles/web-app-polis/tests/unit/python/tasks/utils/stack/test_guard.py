# covers: roles/web-app-polis/tasks/utils/stack/guard.yml roles/web-app-polis/vars/main.yml
from __future__ import annotations

import unittest

from tests.utils.ansible_assert import assert_task, holds, message
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-polis"
MODES = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))[
    "POLIS_PARTICIPATION_MODES"
]
TASK = assert_task(
    ROLE / "tasks" / "utils" / "stack" / "guard.yml",
    "🛑 Refuse an unknown way of taking part in {{ application_id }}",
)


def variables(value: object) -> dict:
    """
    Args:
        value: the configured way of taking part.

    Returns:
        The variables the guard reads.
    """
    return {"POLIS_PARTICIPATION": value, "POLIS_PARTICIPATION_MODES": MODES}


class TestParticipationGuard(unittest.TestCase):
    def test_guests_and_verified_accounts_pass(self) -> None:
        for value in ("guest", "verified"):
            with self.subTest(value=value):
                self.assertTrue(holds(TASK, variables(value)))

    def test_every_other_value_stops_the_deploy(self) -> None:
        for value in ("", "Guest", "guests", "anonymous", True, None):
            with self.subTest(value=value):
                self.assertFalse(holds(TASK, variables(value)))

    def test_the_message_names_the_value_and_both_ways(self) -> None:
        text = message(TASK, variables("anonymous"))
        self.assertIn("'anonymous'", text)
        self.assertIn("guest and verified", text)


if __name__ == "__main__":
    unittest.main()
