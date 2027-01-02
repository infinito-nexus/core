# covers: ansible.cfg roles/sys-svc-wazuh-agent/files/python/watch.py roles/sys-svc-wazuh-agent/tests/integration/python/fixtures/_step.py roles/sys-svc-wazuh-agent/tests/integration/python/fixtures/_engine.py
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/sys-svc-wazuh-agent"
ENGINE = ROLE / "tests/integration/python/fixtures/_engine.py"
STEP = ENGINE.with_name("_step.py")
WATCH = ROLE / "files/python/watch.py"
ANSIBLE = Path(sys.executable).with_name("ansible-playbook")
APPLICATION = "web-app-pixelfed"
SECONDS = 30


class TestTheReporterFollowsTheEngine(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for name in ("container", "logger"):
            shutil.copy(ENGINE, self.folder / name)
            (self.folder / name).chmod(0o755)
        settings = {
            "tag": ROLE.name,
            "field": "NAME_OF_THE_APPLICATION",
            "label": "infinito.application",
            "unnamed": "sys-svc-container",
            "shells": ["bash"],
            "sockets": [],
            "powers": {},
            "images": {},
            "severities": ["CRITICAL"],
            "report": str(self.folder / "report.json"),
            "state": str(self.folder / "state.json"),
            "metric": str(self.folder / "deploy.prom"),
            "pause": 1,
        }
        (self.folder / "settings.json").write_text(json.dumps(settings))

    def happen(self, *actions: str) -> None:
        """
        Args:
            actions: what the engine tells from now on, one a second.
        """
        events = [
            {
                "Action": action,
                "Actor": {
                    "ID": "c1",
                    "Attributes": {
                        "infinito.application": APPLICATION,
                        "name": "web",
                    },
                },
                "timeNano": (number + 1) * 10**9,
            }
            for number, action in enumerate(actions)
        ]
        (self.folder / "events").write_text("\n".join(map(json.dumps, events)))

    def told(self) -> list[str]:
        """
        Returns:
            What the reporter wrote into the journal until the stream ended.
        """
        journal = self.folder / "journal"
        journal.write_text("")
        done = subprocess.run(
            [
                sys.executable,
                WATCH,
                self.folder / "settings.json",
            ],
            env={"PATH": f"{self.folder}:{os.environ['PATH']}"},
            check=False,
            timeout=SECONDS,
        )
        self.assertEqual(1, done.returncode)
        lines = journal.read_text().splitlines()  # nocheck: cache-read tempdir log
        return [json.loads(line)["event"] for line in lines]

    def test_every_event_is_told_once_across_a_restart(self) -> None:
        self.happen("exec_start: bash", "oom")
        self.assertEqual(["container-shell", "container-memory"], self.told())
        self.happen("exec_start: bash", "oom", "exec_start: bash")
        self.assertEqual(["container-shell"], self.told())

    def test_a_failure_ends_it_although_the_engine_stays_silent(self) -> None:
        self.happen("oom")
        (self.folder / "quiet").touch()
        (self.folder / "report.json").write_text("{")
        self.assertEqual(["container-memory"], self.told())


class TestAStepOfARealDeploy(unittest.TestCase):
    def test_it_is_recognised_however_the_platform_sends_it(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            play, answers = Path(folder, "play.json"), Path(folder, "answers")
            argv = [sys.executable, str(STEP), str(WATCH), str(answers)]
            step = {"ansible.builtin.command": {"argv": argv}}
            tasks = [step, {**step, "async": SECONDS, "poll": 1}]
            here = {"hosts": "localhost", "connection": "local", "gather_facts": False}
            play.write_text(json.dumps([{**here, "tasks": tasks}]))
            done = subprocess.run(
                [ANSIBLE, "--inventory", "localhost,", play],
                env={
                    **os.environ,
                    "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                    "ANSIBLE_ASYNC_DIR": folder,
                },
                capture_output=True,
                text=True,
                check=False,
                timeout=2 * SECONDS,
            )
            self.assertEqual(0, done.returncode, done.stdout + done.stderr)
            with answers.open(encoding="utf-8") as held:
                self.assertEqual(["True"] * len(tasks), held.read().split())


if __name__ == "__main__":
    unittest.main()
