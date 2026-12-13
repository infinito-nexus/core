from __future__ import annotations

import json
import re
import unittest

from ansible.parsing.dataloader import DataLoader
from jinja2 import Environment, nodes

from utils.cache.files import PROJECT_ROOT, read_text

HELPER = (
    PROJECT_ROOT / "roles" / "sys-svc-compose" / "tasks" / "utils" / "netns_request.yml"
)
PARAM_RE = re.compile(r"^# Param: (netns_request_\w+)", re.MULTILINE)
LOCALS = {"netns_request_answer", "netns_request_missing", "netns_request_shown_url"}
CALLABLES = {"q", "lookup"}
CONDITIONS = ("when", "until", "changed_when", "failed_when")
NO_LOG = "{{ netns_request_no_log | bool }}"
VALUE_NAMES = re.compile(r"netns_request_(?!missing\b)\w+")


def _tasks() -> list[dict]:
    return DataLoader().load_from_file(str(HELPER), trusted_as_template=True)


def _params() -> list[str]:
    return PARAM_RE.findall(read_text(str(HELPER)))


def _expressions(node, key=None):
    if isinstance(node, dict):
        for child_key, child in node.items():
            yield from _expressions(child_key, None)
            yield from _expressions(child, child_key)
    elif isinstance(node, list):
        for child in node:
            yield from _expressions(child, key)
    elif isinstance(node, str):
        if key in CONDITIONS or key == "that":
            yield "{{ " + node + " }}"
        elif "{{" in node:
            yield node


def _read_names() -> set[str]:
    environment = Environment(autoescape=True)
    return {
        node.name
        for expression in _expressions(_tasks())
        for node in environment.parse(expression).find_all(nodes.Name)
        if node.ctx == "load"
    }


class TestTheInterface(unittest.TestCase):
    def test_every_documented_param_is_read_and_every_read_name_is_documented(
        self,
    ) -> None:
        self.assertEqual(set(_params()), _read_names() - LOCALS - CALLABLES)

    def test_every_task_that_sees_a_value_sets_its_own_no_log(self) -> None:
        for task in _tasks():
            with self.subTest(task=task["name"]):
                if "ansible.builtin.assert" in task:
                    self.assertNotIn("no_log", task)
                    self.assertEqual(
                        set(),
                        set(
                            VALUE_NAMES.findall(
                                json.dumps(task["ansible.builtin.assert"])
                            )
                        ),
                    )
                else:
                    self.assertEqual(NO_LOG, task["no_log"])


if __name__ == "__main__":
    unittest.main()
