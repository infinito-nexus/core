from __future__ import annotations

import unittest

from tests.utils.ansible_assert import evaluate
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

_CORE = PROJECT_ROOT / "roles" / "sys-svc-container" / "tasks" / "00_core.yml"
_FORWARDING = "utils/network/ipv6_forwarding.yml"


def _flatten(tasks: list, guards: tuple) -> list[tuple[dict, tuple]]:
    """Return every leaf task in run order with the guards it runs under.

    Args:
        tasks: a task list, as a task file or a ``block:`` holds it.
        guards: the ``when:`` expressions of the enclosing blocks.
    """
    flat: list[tuple[dict, tuple]] = []
    for task in tasks:
        when = task.get("when", [])
        own = guards + tuple(when if isinstance(when, list) else [when])
        if "block" in task:
            flat.extend(_flatten(task["block"], own))
        else:
            flat.append((task, own))
    return flat


def _installs(task: dict, package_id: str) -> bool:
    module = task.get("package_install")
    if not isinstance(module, dict):
        return False
    ids = module.get("id")
    return package_id in (ids if isinstance(ids, list) else [ids])


class TestIpv6ForwardingWiring(unittest.TestCase):
    def setUp(self) -> None:
        self.tasks = _flatten(load_yaml_any(str(_CORE)), ())
        self.forwarding = self._index(
            f"includes {_FORWARDING}",
            lambda task: task.get("ansible.builtin.include_tasks") == _FORWARDING,
        )

    def _index(self, what: str, match) -> int:
        found = [index for index, (task, _) in enumerate(self.tasks) if match(task)]
        if not found:
            self.fail(f"{_CORE.relative_to(PROJECT_ROOT)} has no task that {what}")
        return found[0]

    def _runs(self, index: int, ipv6: bool) -> bool:
        _, guards = self.tasks[index]
        return all(
            bool(evaluate(guard, {"SYS_SVC_CONTAINER_IPV6": ipv6})) for guard in guards
        )

    def test_forwarding_is_set_before_the_daemon_is_installed(self) -> None:
        daemon = self._index(
            "installs container-runtime",
            lambda task: _installs(task, "container-runtime"),
        )
        self.assertLess(self.forwarding, daemon)

    def test_only_the_standard_flavor_forwards(self) -> None:
        self.assertTrue(self._runs(self.forwarding, ipv6=True))
        self.assertFalse(self._runs(self.forwarding, ipv6=False))

    def test_the_sysctl_tool_is_installed_before_forwarding(self) -> None:
        tool = self._index("installs procps", lambda task: _installs(task, "procps"))
        self.assertLess(tool, self.forwarding)
        for ipv6 in (True, False):
            with self.subTest(ipv6=ipv6):
                self.assertEqual(
                    self._runs(self.forwarding, ipv6), self._runs(tool, ipv6)
                )


if __name__ == "__main__":
    unittest.main()
