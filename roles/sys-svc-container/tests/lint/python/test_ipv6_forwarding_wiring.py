from __future__ import annotations

import unittest

from tests.utils.ansible_assert import evaluate
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

_CORE = PROJECT_ROOT / "roles" / "sys-svc-container" / "tasks" / "00_core.yml"
_FORWARDING = "utils/network/ipv6/forwarding.yml"
_UPLINK = "utils/network/ipv6/uplink.yml"
_BACKENDS = ("", "nftables")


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
        self.forwarding = self._including(_FORWARDING)
        self.uplink = self._including(_UPLINK)

    def _including(self, task_file: str) -> int:
        return self._index(
            f"includes {task_file}",
            lambda task: task.get("ansible.builtin.include_tasks") == task_file,
        )

    def _index(self, what: str, match) -> int:
        found = [index for index, (task, _) in enumerate(self.tasks) if match(task)]
        if not found:
            self.fail(f"{_CORE.relative_to(PROJECT_ROOT)} has no task that {what}")
        return found[0]

    def _runs(self, index: int, ipv6: bool, backend: str) -> bool:
        _, guards = self.tasks[index]
        variables = {
            "SYS_SVC_CONTAINER_IPV6": ipv6,
            "SYS_SVC_CONTAINER_DOCKER_FIREWALL_BACKEND": backend,
        }
        return all(bool(evaluate(guard, variables)) for guard in guards)

    def test_both_run_before_the_daemon_is_installed(self) -> None:
        daemon = self._index(
            "installs container-runtime",
            lambda task: _installs(task, "container-runtime"),
        )
        self.assertLess(self.forwarding, daemon)
        self.assertLess(self.uplink, daemon)

    def test_the_legacy_flavor_touches_no_forwarding(self) -> None:
        for backend in _BACKENDS:
            with self.subTest(backend=backend):
                self.assertFalse(self._runs(self.forwarding, False, backend))
                self.assertFalse(self._runs(self.uplink, False, backend))

    def test_the_role_forwards_only_where_docker_never_does(self) -> None:
        self.assertTrue(self._runs(self.forwarding, True, "nftables"))
        self.assertFalse(self._runs(self.forwarding, True, ""))

    def test_the_iptables_backend_gets_the_uplink_prepared(self) -> None:
        self.assertTrue(self._runs(self.uplink, True, ""))
        self.assertFalse(self._runs(self.uplink, True, "nftables"))

    def test_forwarding_reaches_the_uplink_from_every_playbook_folder(self) -> None:
        tasks = load_yaml_any(str(PROJECT_ROOT / "tasks" / _FORWARDING))
        self.assertEqual(tasks[0].get("ansible.builtin.include_tasks"), _UPLINK)

    def test_the_sysctl_tool_is_installed_first(self) -> None:
        tool = self._index("installs procps", lambda task: _installs(task, "procps"))
        self.assertLess(tool, min(self.forwarding, self.uplink))
        for backend in _BACKENDS:
            with self.subTest(backend=backend):
                self.assertTrue(self._runs(tool, True, backend))
                self.assertFalse(self._runs(tool, False, backend))


if __name__ == "__main__":
    unittest.main()
