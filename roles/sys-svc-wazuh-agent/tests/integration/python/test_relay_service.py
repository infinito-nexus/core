# covers: roles/sys-svc-wazuh-agent/files/python/relay.py roles/sys-ctl-hlth-container/files/python/redact.py
from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests.utils.wazuh.files import now

from . import PROJECT_ROOT

SCRIPTS = (
    PROJECT_ROOT / "roles/sys-svc-wazuh-agent/files/python/relay.py",
    PROJECT_ROOT / "roles/sys-ctl-hlth-container/files/python/redact.py",
)
SECONDS = 10.0


class TestTheServiceBesideTheAgent(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for script in SCRIPTS:
            shutil.copy(script, self.folder)
        self.settings = {
            "replacement": "[REDACTED]",
            "rules": [{"name": "word", "pattern": r"password=(\S+)"}],
            "forms": [{"name": "sign-in", "pattern": "signin "}],
            "views": [],
            "hosts": {},
            "proxy": "svc-prx-openresty",
            "attacks": ["sqli"],
            "reporter": "sys-svc-wazuh-agent",
            "watcher": "web-app-wazuh",
            "profile": "events",
            "profiles": {"web-app-a": "full"},
            "queue": str(self.folder / "queue"),
            "wait": str(self.folder / ".wait"),
            "state": str(self.folder / "state.json"),
            "pause": 0.05,
        }
        self.write()
        self.collector, self.held = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
        for end in (self.collector, self.held):
            self.addCleanup(end.close)

    def write(self) -> None:
        beside = self.folder / "settings.new"
        beside.write_text(json.dumps(self.settings))
        beside.replace(self.folder / "settings.json")

    def service(self) -> subprocess.Popen:
        """
        Returns:
            The service, started as systemd does it: with its socket as input.
        """
        process = subprocess.Popen(
            [sys.executable, self.folder / "relay.py", self.folder / "settings.json"],
            stdin=self.held.fileno(),
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(process.stderr.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def agent(self) -> socket.socket:
        """
        Returns:
            The queue of an agent that has just started.
        """
        (self.folder / "queue").unlink(missing_ok=True)
        queue = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.addCleanup(queue.close)
        queue.bind(str(self.folder / "queue"))
        queue.settimeout(SECONDS)
        return queue

    def line(self, text: str, application: str = "web-app-a") -> None:
        head = f"Dec 29 08:26:40 node-1 {application}[1]: "
        self.collector.send((head + text).encode())

    def state(self) -> dict:
        path = self.folder / "state.json"
        return json.loads(now(path))["applications"] if path.exists() else {}

    def wait_for(self, counted: dict[str, int], application: str = "web-app-a") -> None:
        ends = time.monotonic() + SECONDS
        while self.state().get(application) != counted:
            self.assertLess(time.monotonic(), ends, self.state())
            time.sleep(0.02)

    def test_a_line_reaches_the_agent_in_its_own_protocol_and_redacted(self) -> None:
        queue = self.agent()
        self.service()
        self.line("password=hunter2 hello")
        head, _, payload = queue.recv(65536).partition(b":{")
        self.assertEqual(b"1:journald", head)
        self.assertEqual(
            "password=[REDACTED] hello", json.loads(b"{" + payload)["message"]
        )
        self.wait_for({"received": 1, "sent": 1, "withheld": 0, "failed": 0})

    def test_a_line_waits_while_the_agent_has_no_manager(self) -> None:
        queue = self.agent()
        (self.folder / ".wait").touch()
        self.service()
        self.line("one")
        self.line("two")
        self.wait_for({"received": 1, "sent": 0, "withheld": 0, "failed": 0})
        (self.folder / ".wait").unlink()
        self.assertIn(b'"one"', queue.recv(65536))
        self.assertIn(b'"two"', queue.recv(65536))

    def test_a_line_waits_for_an_agent_that_is_away_and_says_so_once(self) -> None:
        process = self.service()
        self.line("one")
        self.wait_for({"received": 1, "sent": 0, "withheld": 0, "failed": 0})
        self.assertIn(b'"one"', self.agent().recv(65536))
        process.terminate()
        process.wait(SECONDS)
        said = process.stderr.read()
        self.assertEqual(1, said.count("the agent takes no line"), said)
        self.assertNotIn("one", said)

    def test_another_queue_of_a_restarted_agent_is_found(self) -> None:
        first = self.agent()
        self.service()
        self.line("one")
        self.assertIn(b'"one"', first.recv(65536))
        first.close()
        second = self.agent()
        self.line("two")
        self.assertIn(b'"two"', second.recv(65536))

    def test_new_settings_hold_from_the_next_line_on(self) -> None:
        queue = self.agent()
        first = self.service()
        self.line("hello")
        self.assertIn(b"hello", queue.recv(65536))
        self.settings["profiles"] = {"web-app-a": "events"}
        self.write()
        self.line("private")
        self.assertEqual(0, first.wait(SECONDS))
        self.service()
        self.line("signin again")
        self.assertIn(b"signin again", queue.recv(65536))
        self.wait_for({"received": 2, "sent": 1, "withheld": 1, "failed": 0})

    def test_without_its_rules_no_line_leaves(self) -> None:
        queue = self.agent()
        queue.settimeout(0.3)
        self.settings["rules"] = [{"name": "broken", "pattern": "no group"}]
        self.write()
        process = self.service()
        self.line("password=hunter2")
        self.assertNotEqual(0, process.wait(SECONDS))
        self.assertNotIn("hunter2", process.stderr.read())
        with self.assertRaises(TimeoutError):
            queue.recv(65536)


if __name__ == "__main__":
    unittest.main()
