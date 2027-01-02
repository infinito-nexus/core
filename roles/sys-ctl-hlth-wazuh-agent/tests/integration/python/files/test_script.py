# covers: roles/sys-ctl-hlth-wazuh-agent/files/python/script.py
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests.utils.wazuh.files import now
from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-hlth-wazuh-agent/files/python/script.py"
FIXTURE = Path(__file__).parent / "_host.py"
PROGRAMS = ("indexer", "logger", "manager", "systemctl", "timedatectl")
CHECKER, FIELD = "sys-ctl-hlth-wazuh-agent", "NAME_OF_THE_APPLICATION"
UNITS = ["wazuh-agent.service", "wazuh-relay.socket"]
DAEMONS = ("wazuh-manager-remoted", "wazuh-manager-analysisd")
DAY = 86400


class TestTheCheckFromOutside(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.hosts = self.folder / "hosts"
        self.processes = self.folder / "run"
        for folder in (self.hosts, self.processes):
            folder.mkdir()
        for name in PROGRAMS:
            shutil.copy(FIXTURE, self.folder / name)
            (self.folder / name).chmod(0o755)
        self.settings = {
            "host": "node-1",
            "application": CHECKER,
            "field": FIELD,
            "units": UNITS,
            "run_dir": str(self.processes),
            "wait_file": str(self.folder / ".wait"),
            "settle": 0,
            "period": DAY,
            "grace": 0,
            "leads": False,
        }
        self.manager = {
            "pause_file": str(self.folder / ".app-control-state"),
            "hosts": str(self.hosts),
            "processes": "manager status",
            "search": "indexer search",
        }
        (self.folder / "clock").write_text("yes\n")
        (self.folder / "active").write_text("\n".join(UNITS))
        self.agent = self.start("wazuh-agentd")
        self.collector = self.start("wazuh-logcollector")

    def start(self, name: str) -> subprocess.Popen:
        process = subprocess.Popen(["sleep", "60"])
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        (self.processes / f"{name}-{process.pid}.pid").write_text(f"{process.pid}\n")
        return process

    def lead(self, *hosts: str, running: tuple[str, ...] = DAEMONS) -> None:
        """
        Args:
            hosts: the watched hosts of this manager, all heard.
            running: its processes that run.
        """
        self.settings["leads"] = True
        (self.folder / "manager.json").write_text(json.dumps(self.manager))
        for host in hosts:
            path = self.hosts / host
            path.write_text("")
            os.utime(path, (0, 0))
        self.list_processes(running)
        self.hear(*hosts)

    def list_processes(self, running: tuple[str, ...]) -> None:
        lines = [
            f"{name} is running..." if name in running else f"{name} not running..."
            for name in DAEMONS
        ]
        (self.folder / "processes").write_text("\n".join(lines))

    def hear(self, *hosts: str) -> None:
        hits = [{"_source": {"message": f"wazuh watches {host}"}} for host in hosts]
        answer = json.dumps({"hits": {"hits": hits}})
        (self.folder / "answer").write_text(f"{answer}200")

    def check(self) -> tuple[int, list[str]]:
        (self.folder / "settings.json").write_text(json.dumps(self.settings))
        done = subprocess.run(
            [
                *(sys.executable, str(SCRIPT)),
                *(self.folder / "settings.json", self.folder / "manager.json"),
            ],
            env={
                "PATH": f"{self.folder}:{os.environ['PATH']}",
                "FAKE_HOST": str(self.folder),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual("", done.stderr)
        return done.returncode, done.stdout.splitlines()

    def test_a_host_sends_its_marker_under_the_name_of_the_check(self) -> None:
        self.assertEqual((0, []), self.check())
        self.assertEqual(
            [
                "MESSAGE=wazuh watches node-1",
                f"SYSLOG_IDENTIFIER={CHECKER}",
                f"{FIELD}={CHECKER}",
            ],
            now(self.folder / "sent").splitlines(),
        )

    def test_a_stopped_unit_is_named(self) -> None:
        for unit in UNITS:
            with self.subTest(unit=unit):
                active = [name for name in UNITS if name != unit]
                (self.folder / "active").write_text("\n".join(active))
                self.assertEqual((1, [f"{unit} is not active"]), self.check())

    def test_a_dead_agent_below_an_active_unit_is_named(self) -> None:
        for process, name in (
            (self.agent, "wazuh-agentd"),
            (self.collector, "wazuh-logcollector"),
        ):
            with self.subTest(name=name):
                process.kill()
                process.wait()
                code, problems = self.check()
                self.assertEqual(1, code)
                self.assertIn(
                    f"{name} does not run although its unit is active", problems
                )

    def test_a_frozen_collector_is_named_unless_the_agent_froze_it(self) -> None:
        self.collector.send_signal(signal.SIGSTOP)
        problem = "wazuh-logcollector is frozen although the agent is online"
        self.assertEqual((1, [problem]), self.check())
        (self.folder / ".wait").write_text("")
        self.assertEqual((0, []), self.check())

    def test_a_problem_that_is_gone_after_a_while_raises_no_alarm(self) -> None:
        self.settings["settle"] = 3
        self.collector.send_signal(signal.SIGSTOP)
        (self.folder / "settings.json").write_text(json.dumps(self.settings))
        resume = subprocess.Popen(
            ["bash", "-c", f"sleep 1; kill -CONT {self.collector.pid}"]
        )
        self.addCleanup(resume.wait)
        self.assertEqual((0, []), self.check())

    def test_a_clock_that_runs_free_is_named(self) -> None:
        (self.folder / "clock").write_text("no\n")
        code, problems = self.check()
        self.assertEqual(1, code)
        self.assertIn("the clock is not synchronized", problems[0])

    def test_a_host_without_an_agent_looks_at_its_manager_only(self) -> None:
        self.settings["units"] = []
        (self.folder / "active").write_text("")
        self.lead("node-2")
        self.assertEqual((0, []), self.check())
        self.hear()
        self.assertEqual((1, ["Wazuh hears nothing from node-2"]), self.check())

    def test_every_host_wazuh_does_not_hear_is_named(self) -> None:
        self.lead("node-1", "node-2", "node-3")
        self.assertEqual((0, []), self.check())
        self.hear("node-2")
        self.assertEqual(
            (
                1,
                ["Wazuh hears nothing from node-1", "Wazuh hears nothing from node-3"],
            ),
            self.check(),
        )

    def test_a_host_the_manager_has_left_looks_for_nobody(self) -> None:
        self.lead("node-2")
        self.hear()
        self.settings["leads"] = False
        self.assertEqual((0, []), self.check())

    def test_only_markers_of_this_period_count(self) -> None:
        self.lead("node-1")
        self.check()
        asked = json.loads(now(self.folder / "asked"))
        name, since = asked["query"]["bool"]["filter"]
        self.assertEqual({"term": {"service.name": CHECKER}}, name)
        begin = time.strftime("%Y-%m-%dT00:00:00+00:00", time.gmtime())
        self.assertEqual({"range": {"@timestamp": {"gte": begin}}}, since)

    def test_a_host_that_joined_within_the_period_is_not_expected_yet(self) -> None:
        self.lead()
        (self.hosts / "node-9").write_text("")
        self.assertEqual((0, []), self.check())

    def test_a_dead_process_of_the_manager_is_named(self) -> None:
        self.lead("node-1", running=DAEMONS[:1])
        self.assertEqual(
            (1, [f"the Wazuh manager: {DAEMONS[1]} not running..."]), self.check()
        )

    def test_a_stopped_manager_is_named(self) -> None:
        self.lead("node-1")
        (self.folder / "processes").write_text("")
        self.assertEqual((1, ["the Wazuh manager does not run"]), self.check())

    def test_a_stopped_indexer_is_named(self) -> None:
        self.lead("node-1")
        for answer in ("", "000", '{"error": "no"}503'):
            with self.subTest(answer=answer):
                (self.folder / "answer").write_text(answer)
                self.assertEqual(
                    (1, ["the Wazuh indexer does not answer"]), self.check()
                )

    def test_a_paused_manager_raises_no_alarm(self) -> None:
        self.lead("node-1")
        self.hear()
        pause = Path(self.manager["pause_file"])
        pause.write_text("stopped\n")
        code, said = self.check()
        self.assertEqual(0, code)
        self.assertIn("is paused", said[0])
        pause.write_text("started\n")
        self.assertEqual(1, self.check()[0])


if __name__ == "__main__":
    unittest.main()
