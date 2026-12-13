from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/svc-net-tor"
VARS_PATH = ROLE / ROLE_FILE_VARS_MAIN
CORE_PATH = ROLE / "tasks/00_core.yml"
GUARD_INCLUDE = (
    "🛡️ Bound the Tor listeners of every node the egress router does not guard"
)
TORRC_TASK = "📝 Render the torrc of every node"
COMPOSE_TASK = "🧩 For '{{ application_id }}': Load sys-svc-compose"


def _tasks(path) -> list[dict]:
    return list(_walk(load_yaml_any(str(path), default_if_missing=[])))


def _walk(tasks):
    for task in tasks or []:
        yield task
        for section in ("block", "rescue", "always"):
            yield from _walk(task.get(section))


class TestGuardEveryNode(unittest.TestCase):
    def test_every_guard_entry_declares_whether_only_the_router_binds_it(self) -> None:
        entries = load_yaml_any(str(VARS_PATH))["TOR_EGRESS_GUARDED_PORTS"]
        self.assertTrue(entries)
        for entry in entries:
            with self.subTest(entry=entry):
                self.assertIsInstance(entry.get("router"), bool)

    def test_the_guard_reaches_every_node_before_tor_starts(self) -> None:
        names = [task.get("name") for task in _tasks(CORE_PATH)]
        self.assertLess(names.index(TORRC_TASK), names.index(GUARD_INCLUDE))
        self.assertLess(names.index(GUARD_INCLUDE), names.index(COMPOSE_TASK))


if __name__ == "__main__":
    unittest.main()
