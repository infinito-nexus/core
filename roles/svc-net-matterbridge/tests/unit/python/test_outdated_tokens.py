# covers: roles/svc-net-matterbridge/** utils/**
from __future__ import annotations

import json
import unittest

from utils.cache.yaml import load_yaml_any

from ._refusal import TASKS, flat, holds, render


def revoked(known: list[str]) -> list[str]:
    """Return the tokens the deploy ends after it made the token ``new``.

    Args:
        known: the ids of every token Mattermost lists for the bot.
    """
    [task] = [
        task
        for task in flat(load_yaml_any(str(TASKS / "utils/mattermost/bot.yml")))
        if "matterbridge_mattermost_outdated" in task.get("vars", {})
    ]
    facts = {
        "MATTERBRIDGE_MATTERMOST_MMCTL": ["mmctl"],
        "matterbridge_mattermost_token": {"stdout": json.dumps([{"id": "new"}])},
        "matterbridge_mattermost_tokens": {
            "stdout": json.dumps([{"id": name} for name in known])
        },
    }
    facts |= {name: render(text, facts) for name, text in task["vars"].items()}
    if not holds(task, facts):
        return []
    return render(task["ansible.builtin.command"]["argv"], facts)[3:]


class TestOutdatedTokens(unittest.TestCase):
    def test_every_token_but_the_new_one_ends(self) -> None:
        self.assertEqual(sorted(revoked(["old", "new", "older"])), ["old", "older"])

    def test_a_first_deploy_ends_nothing(self) -> None:
        self.assertEqual(revoked(["new"]), [])


if __name__ == "__main__":
    unittest.main()
