from __future__ import annotations

import unittest
from pathlib import Path

from jinja2 import Environment

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

CORE = Path(PROJECT_ROOT) / "roles" / "svc-net-wireguard" / "tasks" / "00_core.yml"
IPV6_FORWARDING = "utils/network/ipv6_forwarding.yml"
INTERFACE_UP = "utils/interface/up.yml"
FRAGMENT = "roles/svc-net-firewall/tasks/02_fragment.yml"

_ENV = Environment(autoescape=True)
_ENV.filters["bool"] = bool


def _holds(expressions, context: dict) -> bool:
    guards = expressions if isinstance(expressions, list) else [expressions]
    return all(bool(_ENV.compile_expression(expr)(**context)) for expr in guards)


def _include(task: dict) -> str:
    target = task.get("ansible.builtin.include_tasks", "")
    return target["file"] if isinstance(target, dict) else target


class TestTheCoreOrder(unittest.TestCase):
    def setUp(self):
        self.tasks = load_yaml_any(str(CORE))

    def _index(self, predicate) -> int:
        return next(index for index, task in enumerate(self.tasks) if predicate(task))

    def _including(self, fragment: str) -> int:
        return self._index(lambda task: fragment in _include(task))

    def _rendering(self) -> int:
        return self._index(
            lambda task: (
                task.get("ansible.builtin.template", {}).get("src") == "wg.conf.j2"
            )
        )

    def test_the_fragment_loads_before_any_interface_is_rendered_or_up(self):
        self.assertLess(self._including(FRAGMENT), self._rendering())
        self.assertLess(self._including(FRAGMENT), self._including(INTERFACE_UP))

    def test_ipv6_forwarding_is_set_before_any_interface_comes_up(self):
        self.assertLess(self._including(IPV6_FORWARDING), self._including(INTERFACE_UP))

    def test_only_the_hub_of_a_dual_overlay_forwards_ipv6(self):
        when = self.tasks[self._including(IPV6_FORWARDING)]["when"]
        self.assertTrue(_holds(when, {"WIREGUARD_HUB_DUAL": True}))
        self.assertFalse(_holds(when, {"WIREGUARD_HUB_DUAL": False}))


if __name__ == "__main__":
    unittest.main()
