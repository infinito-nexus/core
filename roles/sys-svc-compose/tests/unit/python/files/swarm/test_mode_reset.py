import importlib.util
import json
import subprocess
import unittest
from types import ModuleType

from . import PROJECT_ROOT


def _load_module() -> ModuleType:
    path = PROJECT_ROOT / "roles/sys-svc-compose/files/python/swarm/mode_reset.py"
    spec = importlib.util.spec_from_file_location("swarm_mode_reset_mod", str(path))
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def _docker(live: dict[str, dict]):
    """
    Args:
        live: service name -> its ``Spec.Mode`` for every running service.

    Returns:
        A runner answering ``docker service inspect`` like docker does.
    """

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        service = argv[-1]
        if service not in live:
            return subprocess.CompletedProcess(
                argv, 1, "", f"Error response from daemon: no such service: {service}"
            )
        return subprocess.CompletedProcess(argv, 0, json.dumps(live[service]), "")

    return run


class TestModeReset(unittest.TestCase):
    def setUp(self) -> None:
        self.m = _load_module()

    def test_a_service_turned_global_is_reset(self) -> None:
        modes = self.m.desired_modes(
            {"services": {"tor": {"deploy": {"mode": "global"}}}}
        )
        live = {"tor_tor": {"Replicated": {"Replicas": 1}}}
        self.assertEqual(
            self.m.changed_services("tor", modes, _docker(live)), ["tor_tor"]
        )

    def test_a_service_turned_replicated_is_reset(self) -> None:
        modes = self.m.desired_modes({"services": {"tor": {"deploy": {"replicas": 1}}}})
        live = {"tor_tor": {"Global": {}}}
        self.assertEqual(
            self.m.changed_services("tor", modes, _docker(live)), ["tor_tor"]
        )

    def test_an_unchanged_mode_is_kept(self) -> None:
        modes = self.m.desired_modes(
            {"services": {"tor": {"deploy": {"mode": "global"}}, "db": {}}}
        )
        live = {"tor_tor": {"Global": {}}, "tor_db": {"Replicated": {"Replicas": 1}}}
        self.assertEqual(self.m.changed_services("tor", modes, _docker(live)), [])

    def test_a_service_not_yet_running_is_left_to_the_deploy(self) -> None:
        modes = self.m.desired_modes(
            {"services": {"tor": {"deploy": {"mode": "global"}}}}
        )
        self.assertEqual(self.m.changed_services("tor", modes, _docker({})), [])

    def test_an_inspect_failure_other_than_a_missing_service_aborts(self) -> None:
        def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(argv, 1, "", "permission denied")

        with self.assertRaises(RuntimeError):
            self.m.changed_services("tor", {"tor": "Global"}, run)

    def test_an_unknown_mode_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.m.desired_modes({"services": {"tor": {"deploy": {"mode": "daemon"}}}})


if __name__ == "__main__":
    unittest.main()
