from __future__ import annotations

import importlib
import unittest

from cli.administration.deploy.ci.trigger import __main__ as trigger
from tests.utils.ci.trigger import run_trigger

_unit = importlib.import_module(
    "tests.unit.python.cli.administration.deploy.ci.test_trigger"
)
_Stubbed = _unit._Stubbed

_REAL_PROBLEMS = trigger.validate.problems


class TestTriggerMain(_Stubbed, unittest.TestCase):
    def test_priority_is_dispatched_with_the_axis_overrides(self) -> None:
        self.problems.side_effect = _REAL_PROBLEMS
        trial = run_trigger(
            [
                "--priority",
                "web-app-b#1@compose  web-app-a#0@swarm",
                "--workspace",
                "false",
                "--chunk-gate",
                "false",
                "--filesystem",
                "btrfs",
            ]
        )
        self.assertEqual(trial.rc, 0)
        self.assertEqual(
            trial.dispatched[0]["priority"], "web-app-a#0@swarm web-app-b#1@compose"
        )
        self.assertEqual(
            trial.dispatched[0]["config"],
            {"workspace": "false", "chunk_gate": "false", "filesystem": "btrfs"},
        )


if __name__ == "__main__":
    unittest.main()
