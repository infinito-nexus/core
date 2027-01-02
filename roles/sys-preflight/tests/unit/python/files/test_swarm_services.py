from __future__ import annotations

import copy
import importlib.util
import json
import stat
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text

if TYPE_CHECKING:
    from types import ModuleType


def _load_module() -> ModuleType:
    path = PROJECT_ROOT / "roles/sys-preflight/files/python/swarm_services.py"
    spec = importlib.util.spec_from_file_location("swarm_services_mod", str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _service(name: str, created: str, mode: str, running: int) -> dict[str, Any]:
    return {
        "CreatedAt": created,
        "ServiceStatus": {"RunningTasks": running},
        "Spec": {
            "Name": name,
            "Labels": {"com.docker.stack.namespace": name.partition("_")[0]},
            "Mode": {mode: {}},
            "TaskTemplate": {
                "ContainerSpec": {"Env": ["KEY=value"]},
                "Networks": [{"Target": "id-old", "Aliases": ["db"]}],
            },
        },
    }


class Engine:
    def __init__(self, services: list[dict[str, Any]]) -> None:
        """Args:
        services: the service objects the swarm holds.
        """
        self.networks = [
            {
                "Id": "id-old",
                "Name": "postgres",
                "Driver": "overlay",
                "Scope": "swarm",
                "Attachable": True,
                "Labels": {"key": "old", "com.docker.compose.config-hash": "1f"},
                "Options": {
                    "encrypted": "false",
                    "com.docker.network.driver.overlay.vxlanid_list": "4097",
                },
            }
        ]
        self.services = services
        self.posted: list[str] = []
        self.refuse = ""

    def __call__(self, method: str, path: str, body: Any) -> Any:
        if method == "POST":
            if body["Name"] == self.refuse:
                raise RuntimeError("refused")
            self.posted.append(body["Name"])
            if path == "/networks/create":
                self.networks.append({**body, "Id": "id-new"})
            else:
                self.services.append(
                    {
                        "CreatedAt": "9",
                        "ServiceStatus": {"RunningTasks": 1},
                        "Spec": body,
                    }
                )
            return {}
        if path.startswith("/services"):
            return copy.deepcopy(self.services)
        if path == "/networks":
            return copy.deepcopy(self.networks)
        name = path.removeprefix("/networks/").partition("?")[0]
        return next(entry for entry in self.networks if entry["Name"] == name)

    def clear(self) -> None:
        self.networks = []
        self.services = []


class TestSwarmServices(unittest.TestCase):
    def setUp(self) -> None:
        self.m = _load_module()
        self.m.POLL_SECONDS = 0
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name) / "preflight" / "state.json"
        self.engine = Engine(
            [
                _service("matomo_app", "2", "Replicated", 1),
                _service("postgres_db", "1", "Replicated", 1),
                _service("matomo_import", "3", "ReplicatedJob", 0),
                _service("gitea_app", "4", "Replicated", 1),
            ]
        )
        self.moves = {"postgres": ["10.192.9.0/24"]}
        self.wanted = ["matomo_app", "matomo_import", "postgres_db"]

    def _save(self) -> int:
        return self.m.save(self.state, self.moves, self.wanted, self.engine)

    def test_the_services_return_by_age_on_the_moved_network(self) -> None:
        self.assertEqual(self._save(), 2)
        self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o600)
        self.engine.clear()
        self.assertEqual(self.m.restore(self.state, 0, self.engine), 2)
        self.assertEqual(self.engine.posted, ["postgres", "postgres_db", "matomo_app"])
        network = self.engine.networks[0]
        self.assertEqual(network["IPAM"]["Config"], [{"Subnet": "10.192.9.0/24"}])
        self.assertEqual(network["Labels"], {"key": "old"})
        self.assertEqual(network["Options"], {"encrypted": "false"})
        task = self.engine.services[0]["Spec"]["TaskTemplate"]
        self.assertEqual(task["Networks"], [{"Target": "postgres", "Aliases": ["db"]}])
        self.assertEqual(task["ContainerSpec"], {"Env": ["KEY=value"]})
        self.assertFalse(self.state.exists())

    def test_an_interrupted_migration_is_finished_by_the_next_one(self) -> None:
        self._save()
        self.engine.clear()
        self.assertEqual(self.m.save(self.state, {}, [], self.engine), 2)
        self.m.restore(self.state, 0, self.engine)
        self.assertEqual(self.engine.posted, ["postgres", "postgres_db", "matomo_app"])

    def test_what_exists_again_is_no_longer_kept(self) -> None:
        self._save()
        self.assertEqual(self.m.save(self.state, {}, [], self.engine), 0)
        self.assertFalse(self.state.exists())

    def test_a_refused_service_is_named_and_stays_in_the_file(self) -> None:
        self._save()
        self.engine.clear()
        self.engine.refuse = "postgres_db"
        with self.assertRaisesRegex(RuntimeError, "^postgres_db: refused$"):
            self.m.restore(self.state, 0, self.engine)
        self.assertIn("postgres_db", json.loads(read_text(str(self.state)))["services"])
        self.assertIn("matomo_app", self.engine.posted)

    def test_a_service_that_does_not_run_again_is_named(self) -> None:
        self.engine.services[0]["ServiceStatus"]["RunningTasks"] = 2
        self._save()
        self.engine.clear()
        with self.assertRaisesRegex(RuntimeError, "not running after 0 s: matomo_app$"):
            self.m.restore(self.state, 0, self.engine)

    def test_a_restore_without_a_file_changes_nothing(self) -> None:
        self.assertEqual(self.m.restore(self.state, 0, self.engine), 0)
        self.assertEqual(self.engine.posted, [])


if __name__ == "__main__":
    unittest.main()
