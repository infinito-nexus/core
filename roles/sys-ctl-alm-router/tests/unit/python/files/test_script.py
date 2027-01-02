from __future__ import annotations

import contextlib
import hashlib
import hmac
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from utils import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/sys-ctl-alm-router"
_SPEC = importlib.util.spec_from_file_location(
    "sys_ctl_alm_router_script", ROLE / "files/python/script.py"
)
script = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(script)

MAIL_UNIT = "mail@x.service"


class _Host:
    """Stands in for systemd and for Node-RED."""

    def __init__(self, mail: int = 0, answers: tuple = ({"passed": True},)) -> None:
        self.mail = mail
        self.answers = list(answers)
        self.started: list[list[str]] = []
        self.requests: list = []

    def popen(self, command: list[str]) -> _Host:
        self.started.append(command)
        return self

    def wait(self) -> int:
        return self.mail

    def urlopen(self, request, timeout):
        self.requests.append((request, timeout))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(json.dumps(answer).encode())

    @property
    def asked(self) -> list[list[str]]:
        return [json.loads(request.data)["ways"] for request, _ in self.requests]


class TestScript(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "settings.json"

    def run_with(
        self, host: _Host, ways: list[str], alarm: str = "web/app.service"
    ) -> int:
        settings = {
            "url": "https://engine.example/hooks/alarms",
            "key": "shared",
            "answer_seconds": 35,
            "ways": ["telegram", "matrix"],
            "levels": {"error": {"ways": ways}},
        }
        self.file.write_text(json.dumps(settings), encoding="utf-8")
        with (
            patch.object(script.subprocess, "Popen", host.popen),
            patch.object(script.urllib.request, "urlopen", host.urlopen),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return script.main(
                ["--settings", str(self.file), "--mail-unit", MAIL_UNIT, alarm]
            )

    def test_the_mail_goes_out_without_node_red(self) -> None:
        host = _Host()
        self.assertEqual(self.run_with(host, ["mail"]), 0)
        self.assertEqual(host.started, [["systemctl", "start", "--", MAIL_UNIT]])
        self.assertEqual(host.requests, [])

    def test_node_red_gets_the_other_ways_only(self) -> None:
        host = _Host()
        self.assertEqual(self.run_with(host, ["mail", "matrix"]), 0)
        self.assertEqual((len(host.started), host.asked), (1, [["matrix"]]))

    def test_without_an_answer_the_program_fails_so_that_systemd_sends_the_mail(
        self,
    ) -> None:
        for answer in (URLError("refused"), {"passed": False}, [], None):
            with self.subTest(answer=answer):
                host = _Host(answers=(answer,))
                self.assertEqual(self.run_with(host, ["telegram"]), 1)
                self.assertEqual(host.started, [])

    def test_no_second_mail_when_only_the_other_way_failed(self) -> None:
        host = _Host(answers=(URLError("refused"),))
        self.assertEqual(self.run_with(host, ["mail", "telegram"]), 0)
        self.assertEqual(len(host.started), 1)

    def test_a_failed_mail_is_replaced_by_the_ways_left_over(self) -> None:
        host = _Host(mail=1)
        self.assertEqual(self.run_with(host, ["mail"]), 0)
        self.assertEqual(host.asked, [["telegram", "matrix"]])

    def test_no_way_gets_the_alarm_a_second_time_after_a_failed_mail(self) -> None:
        host = _Host(mail=1, answers=({"passed": False}, {"passed": True}))
        self.assertEqual(self.run_with(host, ["mail", "telegram"]), 0)
        self.assertEqual(host.asked, [["telegram"], ["matrix"]])

    def test_the_failure_of_every_way_is_a_failure(self) -> None:
        host = _Host(mail=1, answers=({"passed": False},))
        self.assertEqual(self.run_with(host, ["mail"]), 1)

    def test_the_alarm_is_signed_and_names_the_unit_as_systemd_knows_it(self) -> None:
        host = _Host()
        self.run_with(host, ["telegram"])
        request, timeout = host.requests[0]
        signature = hmac.new(b"shared", request.data, hashlib.sha256).hexdigest()
        alarm = json.loads(request.data)
        self.assertEqual(request.get_header("X-alarm-signature"), signature)
        self.assertEqual((timeout, request.get_method()), (35, "POST"))
        self.assertEqual((alarm["unit"], alarm["level"]), ("web-app.service", "error"))
        self.assertTrue(alarm["id"] and alarm["server"] and alarm["at"])

    def test_the_first_fitting_level_counts_and_the_one_without_patterns_takes_the_rest(
        self,
    ) -> None:
        levels = {
            "rest": {"ways": []},
            "high": {"units": ["disk.*", "store-*"]},
            "low": {"units": ["store-cache.*", "sweep-*"]},
        }
        for unit, level in (
            ("disk.service", "high"),
            ("store-cache.service", "high"),
            ("sweep-logs.service", "low"),
            ("my-disk.service", "rest"),
        ):
            with self.subTest(unit=unit):
                self.assertEqual(script.level_of(unit, levels), level)


if __name__ == "__main__":
    unittest.main()
