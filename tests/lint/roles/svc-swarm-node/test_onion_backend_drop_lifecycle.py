from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module(
    "tests.unit.python.roles.svc-swarm-node.test_onion_backend_drop_lifecycle"
)
SCOPES = _unit.SCOPES
before_first_stack = _unit.before_first_stack
evaluates = _unit.evaluates


class TestOnionBackendsInEveryPlay(unittest.TestCase):
    def test_every_play_evaluates_the_list_from_a_carrier_parked_after_placing(
        self,
    ) -> None:
        for playbook in SCOPES:
            ordered = before_first_stack(playbook)
            with self.subTest(playbook=playbook):
                evaluation = next(
                    index for index, (task, _) in enumerate(ordered) if evaluates(task)
                )
                placed = max(
                    index
                    for index, (task, _) in enumerate(ordered)
                    if "ansible.builtin.add_host" in task
                )
                carrier = max(
                    index
                    for index, (task, _) in enumerate(ordered[:evaluation])
                    if "applications_carrier" in task
                )
                self.assertGreater(carrier, placed)
                self.assertFalse(
                    ordered[carrier][0]["applications_carrier"].get("clear")
                )


if __name__ == "__main__":
    unittest.main()
