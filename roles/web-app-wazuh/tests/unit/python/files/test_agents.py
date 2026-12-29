from __future__ import annotations

import io
import json
import runpy
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from tests.utils.wazuh.api import ACCOUNT, PASSWORD, WazuhApi

from . import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-wazuh/files/python/agents.py"
API_PORT = 4321
ENV = {
    "WAZUH_AGENT_NAME": "node-2",
    "WAZUH_API_CA": "/etc/wazuh-manager/certs/root-ca.pem",
    "WAZUH_API_PORT": str(API_PORT),
    "API_USERNAME": ACCOUNT,
    "WAZUH_MANAGER_API_PASSWORD": PASSWORD,
}


def _manager(*agents: tuple[str, str, str], refuses: bool = False) -> WazuhApi:
    listed = [
        dict(zip(("id", "name", "status"), agent, strict=True)) for agent in agents
    ]
    return WazuhApi(listed, API_PORT, refuses)


def _run(manager: WazuhApi, action: str) -> list[dict]:
    out = io.StringIO()
    with (
        patch("http.client.HTTPSConnection", manager),
        patch("ssl.create_default_context"),
        patch.dict("os.environ", {**ENV, "WAZUH_AGENT_ACTION": action}),
        redirect_stdout(out),
    ):
        runpy.run_path(str(SCRIPT), run_name="__main__")
    return json.loads(out.getvalue())


class TestTheManagerIsAskedForOneHost(unittest.TestCase):
    def test_only_the_agents_of_the_host_are_listed(self) -> None:
        manager = _manager(("001", "node-1", "active"), ("002", "node-2", "pending"))
        self.assertEqual(
            [{"id": "002", "name": "node-2", "status": "pending"}],
            _run(manager, "list"),
        )

    def test_the_port_of_the_inventory_is_dialled(self) -> None:
        with (
            patch.dict(ENV, {"WAZUH_API_PORT": str(API_PORT + 1)}),
            self.assertRaises(ConnectionRefusedError),
        ):
            _run(_manager(("002", "node-2", "active")), "list")

    def test_removing_a_host_leaves_the_others(self) -> None:
        manager = _manager(
            ("001", "node-1", "active"),
            ("002", "node-2", "active"),
            ("003", "node-2", "never_connected"),
        )
        _run(manager, "remove")
        self.assertEqual(["001"], [agent["id"] for agent in manager.agents])

    def test_a_host_whose_name_differs_in_case_is_another_host(self) -> None:
        manager = _manager(("001", "NODE-2", "active"), ("002", "node-2", "active"))
        self.assertEqual(["002"], [agent["id"] for agent in _run(manager, "active")])
        _run(manager, "remove")
        self.assertEqual(["001"], [agent["id"] for agent in manager.agents])

    def test_removing_an_unknown_host_is_no_fault(self) -> None:
        manager = _manager(("001", "node-1", "active"))
        self.assertEqual([], _run(manager, "remove"))
        self.assertEqual(1, len(manager.agents))

    def test_a_refused_removal_fails(self) -> None:
        manager = _manager(("002", "node-2", "active"), refuses=True)
        with self.assertRaises(RuntimeError):
            _run(manager, "remove")

    def test_a_wrong_password_fails(self) -> None:
        with (
            patch.dict(ENV, {"WAZUH_MANAGER_API_PASSWORD": "wr0ng"}),
            self.assertRaisesRegex(RuntimeError, "HTTP 401"),
        ):
            _run(_manager(("002", "node-2", "active")), "list")

    def test_only_one_active_agent_proves_the_host_is_watched(self) -> None:
        self.assertTrue(_run(_manager(("002", "node-2", "active")), "active"))
        unwatched = {
            "none": (),
            "gone quiet": (("002", "node-2", "disconnected"),),
            "another host": (("001", "node-1", "active"),),
            "twice": (("002", "node-2", "active"), ("003", "node-2", "active")),
        }
        for case, agents in unwatched.items():
            with self.subTest(case=case), self.assertRaises(SystemExit) as stopped:
                _run(_manager(*agents), "active")
            self.assertIn("node-2", str(stopped.exception))

    def test_an_unknown_action_changes_nothing(self) -> None:
        manager = _manager(("002", "node-2", "active"))
        with self.assertRaises(ValueError):
            _run(manager, "purge")
        self.assertEqual(1, len(manager.agents))


if __name__ == "__main__":
    unittest.main()
