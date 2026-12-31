# covers: roles/sys-svc-wazuh-agent/files/python/mark.py roles/sys-svc-wazuh-agent/tests/integration/python/fixtures/_host.py
from __future__ import annotations

import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.utils.wazuh.files import now
from utils import PROJECT_ROOT
from utils.cache.files import read_text

ROLE = PROJECT_ROOT / "roles/sys-svc-wazuh-agent"
SCRIPT = ROLE / "files/python/mark.py"
FIXTURE = ROLE / "tests/integration/python/fixtures/_host.py"
PROGRAMS = ("container", "curl", "journalctl", "logger", "systemctl")
FIELD = "NAME_OF_THE_APPLICATION"
MARKER = "infinito-marker-0123456789abcdef0123456789abcdef"
LINE = f'signin result=ok way=probe account="{MARKER}"'
CONTAINER, UNIT, PROXY = "web-app-container", "web-svc-unit", "web-svc-proxy"


def target(application: str, log: str = "stdout", profile: str = "full") -> dict:
    return {
        "application": application,
        "log": log,
        "unit": f"{application}.service" if log == "unit" else "",
        "profile": profile,
        "instance": f"/nowhere/{application}",
        "url": f"https://{application}.example/" if log == "proxy" else "",
    }


class MarkedHost(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for name in PROGRAMS:
            shutil.copy(FIXTURE, self.folder / name)
            (self.folder / name).chmod(0o755)
        self.journal = self.folder / "journal"
        self.journal.write_text("")
        self.host: dict = {"containers": {}, "fields": {}, "names": {}}
        self.targets: list[dict] = []
        self.state = self.folder / "state.json"

    def run_container(self, application: str, **streams: object) -> subprocess.Popen:
        """
        Args:
            application: the application of its label.
            streams: ``stdout`` and ``stderr`` of its program.
        """
        given = {"stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL, **streams}
        process = subprocess.Popen(["sleep", "60"], **given)
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        number = str(len(self.host["containers"]))
        self.host["containers"][number] = {
            "pid": process.pid,
            "application": application,
        }
        return process

    def write_journal(self, application: str, text: str = LINE) -> None:
        with self.journal.open("a") as file:
            file.write(json.dumps({FIELD: application, "MESSAGE": text}) + "\n")

    def count(self, application: str, received: int, sent: int) -> None:
        counted = {"received": received, "sent": sent, "withheld": 0, "failed": 0}
        self.state.write_text(json.dumps({"applications": {application: counted}}))

    def ask(self, action: str, **more: object) -> dict:
        (self.folder / "host.json").write_text(json.dumps(self.host))
        settings = {
            "marker": MARKER,
            "targets": self.targets,
            "label": "infinito.application",
            "field": FIELD,
            "proxy": "svc-prx-openresty",
            "pause_file": ".app-control-state",
            "state": str(self.state),
            "sent": {},
            **more,
        }
        done = subprocess.run(
            [sys.executable, "-c", read_text(str(SCRIPT)), action],
            input=json.dumps(settings),
            env={
                "PATH": f"{self.folder}:{os.environ['PATH']}",
                "FAKE_HOST": str(self.folder / "host.json"),
                "FAKE_JOURNAL": str(self.journal),
                "FAKE_FIELD": FIELD,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)

    def entries(self) -> list[dict]:
        return [json.loads(line) for line in now(self.journal).splitlines()]


class TestTheMarkerGoesWhereTheApplicationLogs(MarkedHost, unittest.TestCase):
    def _read(self, stream: object) -> str:
        ready = select.select([stream], [], [], 5)[0]
        return os.read(ready[0].fileno(), 4096).decode() if ready else ""

    def test_every_container_of_an_application_gets_one_line(self) -> None:
        self.targets = [target(CONTAINER)]
        first, second = self.run_container(CONTAINER), self.run_container(CONTAINER)
        other = self.run_container("web-app-other")
        self.assertEqual(
            "the log of the application", self.ask("send")[CONTAINER]["station"]
        )
        self.assertEqual(f"{LINE}\n", self._read(first.stdout))
        self.assertEqual(f"{LINE}\n", self._read(second.stdout))
        self.assertEqual([], select.select([other.stdout], [], [], 0)[0])

    def test_the_other_stream_is_used_when_the_first_goes_into_a_file(self) -> None:
        self.targets = [target(CONTAINER)]
        with (self.folder / "own.log").open("w") as own:
            process = self.run_container(CONTAINER, stdout=own, stderr=subprocess.PIPE)
        self.ask("send")
        self.assertEqual(f"{LINE}\n", self._read(process.stderr))
        self.assertEqual("", now(self.folder / "own.log"))

    def test_a_program_that_logs_into_files_only_is_named(self) -> None:
        self.targets = [target(CONTAINER)]
        self.run_container(CONTAINER, stdout=subprocess.DEVNULL)
        found = self.ask("send")[CONTAINER]
        self.assertEqual("nowhere", found["station"])
        self.assertIn(f"label=infinito.application={CONTAINER}", found["next"])

    def test_an_application_without_a_container_here_is_elsewhere(self) -> None:
        self.targets = [target(CONTAINER)]
        self.assertEqual("elsewhere", self.ask("send")[CONTAINER]["station"])

    def test_a_unit_is_marked_under_the_name_it_really_carries(self) -> None:
        self.targets = [target(UNIT, "unit")]
        for fields in (
            [f"{FIELD}={UNIT}"],
            ["OTHER=1", f"{FIELD}={UNIT}"],
            [f"OTHER=1 {FIELD}={UNIT}"],
        ):
            with self.subTest(fields=fields):
                self.journal.write_text("")
                self.host["fields"] = {f"{UNIT}.service": fields}
                found = self.ask("send")[UNIT]
                self.assertEqual("the log of the application", found["station"])
                self.assertEqual(
                    [
                        {
                            "MESSAGE": LINE,
                            "SYSLOG_IDENTIFIER": UNIT,
                            "OBJECT_SYSTEMD_UNIT": f"{UNIT}.service",
                            FIELD: UNIT,
                        }
                    ],
                    self.entries(),
                )

    def test_a_unit_without_its_name_is_no_success(self) -> None:
        self.targets = [target(UNIT, "unit")]
        for fields in ([""], [f"{FIELD}={UNIT}-other"], [f"X{FIELD}={UNIT}"]):
            with self.subTest(fields=fields):
                self.host["fields"] = {f"{UNIT}.service": fields}
                found = self.ask("send")[UNIT]
                self.assertEqual("nowhere", found["station"])
                self.assertIn(f"{UNIT}.service", found["next"])
        self.assertEqual([], self.entries())

    def test_an_application_behind_the_proxy_gets_a_request(self) -> None:
        self.host["names"] = {f"{PROXY}.example": [0, PROXY]}
        for profile, path in {
            "full": f"/{MARKER}",
            "events": f"/.git/{MARKER}",
        }.items():
            with self.subTest(profile=profile):
                self.journal.write_text("")
                self.targets = [target(PROXY, "proxy", profile)]
                found = self.ask("send")[PROXY]
                self.assertEqual("the log of the application", found["station"])
                self.assertIn(f'"GET {path} HTTP/1.1"', self.entries()[0]["MESSAGE"])

    def test_a_host_without_the_proxy_is_not_the_one_to_ask(self) -> None:
        self.targets = [target(PROXY, "proxy")]
        for code, station in {7: "elsewhere", 60: "nowhere"}.items():
            with self.subTest(code=code):
                self.host["names"] = {f"{PROXY}.example": [code, PROXY]}
                self.assertEqual(station, self.ask("send")[PROXY]["station"])

    def test_a_paused_application_is_left_alone(self) -> None:
        process = self.run_container(CONTAINER)
        pause = self.folder / ".app-control-state"
        self.targets = [{**target(CONTAINER), "instance": str(self.folder)}]
        pause.write_text("stopped\n")
        self.assertEqual("paused", self.ask("send")[CONTAINER]["station"])
        self.assertEqual([], select.select([process.stdout], [], [], 0)[0])
        pause.write_text("started\n")
        self.assertEqual(
            "the log of the application", self.ask("send")[CONTAINER]["station"]
        )


class TestTheLastStationIsFound(MarkedHost, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.targets = [target(CONTAINER)]
        self.run_container(CONTAINER)
        self.count(CONTAINER, received=5, sent=4)
        self.sent = self.ask("send")

    def _station(self) -> dict:
        return self.ask("trace", sent=self.sent)[CONTAINER]

    def test_a_line_the_journal_does_not_name_stopped_in_the_log(self) -> None:
        self.write_journal("web-app-other")
        found = self._station()
        self.assertEqual("the log of the application", found["station"])
        self.assertIn(MARKER, found["next"])

    def test_a_line_the_agent_did_not_read_stopped_in_the_journal(self) -> None:
        self.write_journal(CONTAINER)
        found = self._station()
        self.assertEqual("the journal", found["station"])
        self.assertEqual("systemctl status wazuh-agent wazuh-relay", found["next"])

    def test_a_line_that_was_held_back_stopped_in_the_redaction_service(self) -> None:
        self.write_journal(CONTAINER)
        self.count(CONTAINER, received=6, sent=4)
        self.assertEqual("the redaction service", self._station()["station"])

    def test_a_line_that_was_passed_on_left_with_the_agent(self) -> None:
        self.write_journal(CONTAINER)
        self.count(CONTAINER, received=6, sent=5)
        found = self._station()
        self.assertEqual("the Wazuh agent", found["station"])
        self.assertEqual(f"journalctl {FIELD}={CONTAINER} --lines=20", found["next"])

    def test_a_request_is_looked_for_under_the_name_the_proxy_wrote(self) -> None:
        self.targets = [target(PROXY, "proxy")]
        self.host["names"] = {f"{PROXY}.example": [0, PROXY]}
        self.sent = self.ask("send")
        self.count(PROXY, received=1, sent=1)
        found = self.ask("trace", sent=self.sent)[PROXY]
        self.assertEqual("the Wazuh agent", found["station"])

    def test_what_was_never_written_keeps_its_station(self) -> None:
        self.targets = [target("web-app-missing")]
        self.sent = self.ask("send")
        self.assertEqual(self.sent, self.ask("trace", sent=self.sent))


if __name__ == "__main__":
    unittest.main()
