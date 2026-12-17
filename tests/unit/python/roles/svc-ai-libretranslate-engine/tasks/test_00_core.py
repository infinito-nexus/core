from __future__ import annotations

import unittest
from typing import TYPE_CHECKING

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.templating.ansible import _trust_as_template

if TYPE_CHECKING:
    from pathlib import Path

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


def _argv(models_dir: Path) -> list[str]:
    """
    Args:
        models_dir: the directory the prune task points at.

    Returns:
        The prune task's argv, rendered.
    """
    templar = Templar(
        loader=DataLoader(),
        variables={"LIBRETRANSLATE_ENGINE_MODELS_DIR": str(models_dir)},
    )
    return [
        str(templar.template(_trust_as_template(str(part))))
        for part in _task(PRUNE)["ansible.builtin.command"]["argv"]
    ]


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
