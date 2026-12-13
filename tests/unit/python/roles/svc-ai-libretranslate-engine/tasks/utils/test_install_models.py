from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.templating.ansible import _trust_as_template

INSTALL = (
    PROJECT_ROOT / "roles/svc-ai-libretranslate-engine/tasks/utils/install_models.yml"
)
WAIT = "⏳ Wait until {{ application_id }} finished its own boot"
PREFETCH = "📥 Install the Argos models into {{ application_id }}"


def _tasks() -> list[dict]:
    """
    Returns:
        The model install tasks.
    """
    return load_yaml_any(str(INSTALL), default_if_missing=[])


def _render(task: dict, value: str, variables: dict) -> str:
    """
    Args:
        task: the task whose own vars join the context.
        value: a task field.
        variables: the play variables the field reads.

    Returns:
        The field rendered.
    """
    context = dict(variables)
    for key, raw in (task.get("vars") or {}).items():
        context[key] = _trust_as_template(raw)
    templar = Templar(loader=DataLoader(), variables=context)
    return str(templar.template(_trust_as_template(str(value))))


class TestWaitPlacement(unittest.TestCase):
    def setUp(self) -> None:
        self.tasks = _tasks()
        self.names = [task.get("name") for task in self.tasks]
        self.wait = self.tasks[self.names.index(WAIT)]

    def test_the_wait_runs_before_the_prefetch_and_outside_its_retries(self) -> None:
        self.assertLess(self.names.index(WAIT), self.names.index(PREFETCH))
        self.assertNotIn(
            "health",
            self.tasks[self.names.index(PREFETCH)]["ansible.builtin.shell"]["cmd"],
        )

    def test_the_wait_budget_is_the_configured_prefetch_timeout(self) -> None:
        for budget in (1800, 60):
            variables = {"LIBRETRANSLATE_ENGINE_PREFETCH_TIMEOUT": budget}
            retries = int(_render(self.wait, self.wait["retries"], variables))
            delay = int(_render(self.wait, self.wait["delay"], variables))

            self.assertEqual(retries * delay, budget)


if __name__ == "__main__":
    unittest.main()
