import importlib
import unittest

from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "tests.unit.python.roles.sys-svc-container.test_mtu_probe"
)
ROLE = _unit.ROLE
_task = _unit._task


class TestAutomtuProbeWindow(unittest.TestCase):
    def test_the_window_comes_from_automtu_not_from_gathered_facts(self) -> None:
        tasks = load_yaml_any(ROLE / "tasks" / "_mtu.yml")
        egress = _task(tasks, "automtu_egress")
        detect = _task(tasks, "automtu_mtu")
        self.assertLess(tasks.index(egress), tasks.index(detect))


if __name__ == "__main__":
    unittest.main()
