from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

CORE = PROJECT_ROOT / "roles/svc-ai-libretranslate-engine/tasks/00_core.yml"
PRUNE = "🧹 Remove the partial Argos packages of {{ application_id }}"
MKDIR = "📁 Create the node-local model directory of {{ application_id }}"
FLUSH = "🚿 Flush compose handlers for {{ application_id }}"


def _tasks() -> list[dict]:
    """
    Returns:
        The role's core tasks.
    """
    return load_yaml_any(str(CORE), default_if_missing=[])


def _task(name: str) -> dict:
    """
    Args:
        name: the unrendered task name.

    Returns:
        The core task carrying that name.
    """
    return next(task for task in _tasks() if task.get("name") == name)


class TestPruneOrder(unittest.TestCase):
    def setUp(self) -> None:
        self.names = [task.get("name") for task in _tasks()]

    def test_the_prune_runs_after_the_directory_exists_and_before_compose_up(
        self,
    ) -> None:
        self.assertLess(self.names.index(MKDIR), self.names.index(PRUNE))
        self.assertLess(self.names.index(PRUNE), self.names.index(FLUSH))

    def test_the_prune_runs_on_every_node_the_directory_exists_on(self) -> None:
        prune, mkdir = _task(PRUNE), _task(MKDIR)

        self.assertEqual(prune["loop"], mkdir["loop"])
        self.assertEqual(prune["delegate_to"], mkdir["delegate_to"])


if __name__ == "__main__":
    unittest.main()
