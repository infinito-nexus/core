from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.templating.ansible import _trust_as_template

BRIDGE = PROJECT_ROOT / "roles/sys-svc-compose/tasks/utils/network/create/bridge.yml"
FACT = "sys_svc_compose_bridge_mtu_drift"
DEFAULTED = "(sys_svc_compose_bridge_mtu.stdout | trim or '1500')"
UNDEFAULTED = "sys_svc_compose_bridge_mtu.stdout | trim"


def _drift(tasks: list[dict]) -> str:
    return next(
        task["ansible.builtin.set_fact"][FACT]
        for task in tasks
        if FACT in task.get("ansible.builtin.set_fact", {})
    )


def _mutated(old: str, new: str) -> list[dict]:
    """Args:
        old: text that must occur in the real file.
        new: its replacement.

    Returns:
        The real bridge tasks with one textual edit applied.
    """
    source = read_text(str(BRIDGE))
    if old not in source:
        raise AssertionError(f"{BRIDGE} no longer contains {old!r}")
    return load_yaml_str(source.replace(old, new, 1))


def _drifts(expression: str, probe: dict, daemon_mtu: object) -> bool:
    """Args:
        expression: the drift fact.
        probe: the registered result of the MTU inspect task.
        daemon_mtu: the value SYS_DOCKER_DAEMONM_MTU holds.

    Returns:
        Whether the network runs at another MTU than the daemon.
    """
    templar = Templar(
        loader=DataLoader(),
        variables={
            "sys_svc_compose_bridge_mtu": probe,
            "SYS_DOCKER_DAEMONM_MTU": daemon_mtu,
        },
    )
    return templar.template(_trust_as_template(expression))


def _stops(tasks: list[dict], *, drift: bool, stale: bool) -> bool:
    """Args:
        tasks: the bridge tasks.
        drift: whether the network runs at another MTU than the daemon.
        stale: whether this role makes the network anew.

    Returns:
        Whether the deploy stops because of the MTU.
    """
    variables = {FACT: drift, "sys_svc_compose_bridge_stale": stale}
    templar = Templar(loader=DataLoader(), variables=variables)
    return any(
        all(
            templar.template(_trust_as_template("{{ " + condition + " }}"))
            for condition in task["when"]
        )
        for task in tasks
        if "ansible.builtin.fail" in task and isinstance(task["when"], list)
    )


def _inspected(stdout: str) -> dict:
    return {"stdout": stdout, "changed": False, "skipped": False}


class TestBridgeMtuDrift(unittest.TestCase):
    def setUp(self) -> None:
        self.expression = _drift(load_yaml_any(str(BRIDGE), default_if_missing=[]))

    def test_a_bridge_without_the_mtu_option_matches_a_1500_daemon(self):
        self.assertFalse(_drifts(self.expression, _inspected(""), 1500))

    def test_a_blank_probe_with_whitespace_matches_a_1500_daemon(self):
        self.assertFalse(_drifts(self.expression, _inspected(" \n"), "1500"))

    def test_a_bridge_without_the_mtu_option_drifts_from_a_1450_daemon(self):
        self.assertTrue(_drifts(self.expression, _inspected(""), 1450))

    def test_a_bridge_at_the_daemon_mtu_passes(self):
        self.assertFalse(_drifts(self.expression, _inspected("1450"), 1450))

    def test_a_bridge_at_another_mtu_drifts(self):
        self.assertTrue(_drifts(self.expression, _inspected("1500"), 1450))

    def test_a_skipped_probe_never_drifts(self):
        self.assertFalse(
            _drifts(self.expression, {"skipped": True, "changed": False}, 1450)
        )

    def test_only_a_role_that_does_not_make_the_network_anew_stops(self):
        tasks = load_yaml_any(str(BRIDGE), default_if_missing=[])
        self.assertTrue(_stops(tasks, drift=True, stale=False))
        self.assertFalse(_stops(tasks, drift=True, stale=True))
        self.assertFalse(_stops(tasks, drift=False, stale=False))


class TestNegativeControl(unittest.TestCase):
    def test_without_the_default_a_blank_probe_drifts_from_a_1500_daemon(self):
        expression = _drift(_mutated(DEFAULTED, UNDEFAULTED))
        self.assertTrue(_drifts(expression, _inspected(""), 1500))


if __name__ == "__main__":
    unittest.main()
