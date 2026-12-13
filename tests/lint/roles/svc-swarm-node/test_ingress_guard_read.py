"""The ingress guard read fails when the stack host cannot see the swarm's services.

The join and the refresh build the ingress guard and the onion backend drop
from this read. A stack host that is an active swarm member without control
would print nothing, and the onion backend drop would shrink to the configured
list while a stale host-mode publish still binds its port.
"""

from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

JOIN = PROJECT_ROOT / "roles" / "svc-swarm-node" / "tasks" / "00_core" / "join.yml"


class TestIngressGuardJoinOrder(unittest.TestCase):
    def test_the_container_cli_is_loaded_before_the_guard_reads_the_swarm(
        self,
    ) -> None:
        tasks = load_yaml_any(str(JOIN))
        load = next(
            (
                index
                for index, task in enumerate(tasks)
                if task.get("ansible.builtin.include_role", {}).get("name")
                == "sys-svc-container"
            ),
            None,
        )
        self.assertIsNotNone(load, "join.yml never loads sys-svc-container")
        guard = next(
            index
            for index, task in enumerate(tasks)
            if task.get("ansible.builtin.include_tasks") == "00_core/ingress_guard.yml"
        )
        self.assertLess(load, guard)


if __name__ == "__main__":
    unittest.main()
