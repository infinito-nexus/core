# covers: utils/tests/wazuh/rules.py
from __future__ import annotations

import contextlib
import io
import unittest
from datetime import UTC, datetime, timedelta

from utils.tests.wazuh import (
    PROBE_ATTACK,
    PROBE_CVE,
    PROBE_LOGIN,
    PROBE_REQUEST,
    PROBE_SHELL,
)
from utils.tests.wazuh.manager import ROLES_DIR
from utils.tests.wazuh.rules import Judge, answers_of, live_proofs

GIT, CLOUD = "web-app-gitea", "web-app-nextcloud"
NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
JOB = "https://ci.example/job/1"
BEFORE = "https://ci.example/job/0"


class Wazuh:
    """A manager whose decoders name the application a line starts with.

    A line finds what stands behind its colon, and ten lines about a refused
    password are too many while they are younger than ten minutes.
    """

    def __init__(self) -> None:
        self.stored: list[tuple[tuple[str, str], int, datetime]] = []
        self.time = NOW

    def look(self, line: dict, title: str) -> dict:
        application, _, found = line["message"].partition(": ")
        errors = ["no decoder"] if title != "shared" else []
        fields = {
            "service": {"name": application},
            "source": {"address": "192.0.2.1"},
            "refused": "password" in found,
            "time": datetime.fromisoformat(line["time"]),
        }
        rules = [f"{application}: {found}"] if found[:1].isupper() else []
        return {"fields": fields, "errors": errors, "rules": rules}

    def store(self, fields: dict, copies: int) -> None:
        if fields["refused"]:
            group = fields["service"]["name"], fields["source"]["address"]
            self.stored.append((group, copies, fields["time"]))

    def alerts(self) -> dict[tuple[str, str], set[str]]:
        return {
            group: {"sign-in"}
            for group, copies, stored in self.stored
            if copies >= 10 and self.time - stored < timedelta(minutes=10)
        }

    def clock(self) -> datetime:
        self.time += timedelta(minutes=4)
        return self.time


def record(app: str = GIT, *, passed: bool = True, **probes: dict) -> dict:
    names = {
        "request": PROBE_REQUEST,
        "attack": PROBE_ATTACK,
        "login": PROBE_LOGIN,
        "shell": PROBE_SHELL,
        "weakness": PROBE_CVE,
    }
    return {
        "job": JOB,
        "date": "2026-12-29",
        "row": {"mode": "compose", "distro": "debian", "variant": "0"},
        "tested": [app],
        "passed": passed,
        "findings": {app: "a finding"},
        "silent": {},
        "apps": {app: {names[key]: said for key, said in probes.items()}},
    }


def line(message: str) -> dict:
    return {"line": {"time": "2026-10-01T00:00:00Z", "message": message}}


class TestTheJudge(unittest.TestCase):
    def judge(self, *records: dict, ledger: dict | None = None) -> tuple:
        """
        Returns:
            The proven probes, the errors and what the judge said.
        """
        self.wazuh = Wazuh()
        answers = answers_of(ROLES_DIR)
        judge = Judge(self.wazuh, "shared", 10, self.wazuh.clock, answers)
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            for one in records:
                judge.take(one)
            proven = judge.conclude(ledger or {})
        return proven, judge.errors, said.getvalue()

    def assert_error(self, errors: list[str], *parts: str) -> None:
        (error,) = errors
        for part in parts:
            self.assertIn(part, error)

    def test_each_line_that_is_read_right_is_a_proof(self) -> None:
        proven, errors, _ = self.judge(
            record(
                request=line(f"{GIT}: a page"),
                attack=line(f"{GIT}: SQL injection attempt"),
                login=line(f"{GIT}: wrong password"),
            )
        )
        self.assertEqual([], errors)
        proof = {"date": "2026-12-29", "job": JOB}
        self.assertEqual(
            {GIT: dict.fromkeys((PROBE_REQUEST, PROBE_ATTACK, PROBE_LOGIN), proof)},
            proven,
        )

    def test_a_line_of_another_format_fails_and_names_the_application(self) -> None:
        for probes, message in (
            ({"request": line("changed: a page")}, "service.name is 'changed'"),
            ({"attack": line(f"{GIT}: get /")}, "finds nothing"),
            ({"login": line(f"{GIT}: refused")}, "finds nothing"),
        ):
            with self.subTest(probes=probes):
                proven, errors, _ = self.judge(record(**probes))
                self.assertEqual({}, proven)
                self.assert_error(errors, GIT, "compose debian", message)

    def test_only_the_rule_of_a_probe_proves_it(self) -> None:
        shell = f"{GIT}: Shell opened in the container gitea"
        weakness = f"{GIT}: The image gitea:1.25 holds CVE-0000-0000"
        right = record(shell=line(shell), weakness=line(weakness))
        proven, errors, _ = self.judge(right)
        self.assertEqual([], errors)
        self.assertEqual({PROBE_SHELL, PROBE_CVE}, proven[GIT].keys())
        for probes in (
            {"attack": line(f"{GIT}: An error of the application, no attempt")},
            {"shell": line(weakness)},
            {"weakness": line(shell)},
        ):
            with self.subTest(probes=probes):
                proven, errors, _ = self.judge(record(**probes))
                self.assertEqual({}, proven)
                self.assert_error(errors, GIT, "Wazuh finds")

    def test_the_lines_that_are_counted_are_young_after_a_long_run(self) -> None:
        many = [
            record(f"web-app-{n}", login=line(f"web-app-{n}: wrong password"))
            for n in "ab"
        ]
        rest = [record(request=line(f"{GIT}: a page")) for _ in range(9)]
        proven, errors, _ = self.judge(*many, *rest)
        self.assertEqual([], errors)
        self.assertEqual({"web-app-a", "web-app-b", GIT}, proven.keys())

    def test_a_good_deploy_does_not_hide_the_changed_line_of_another(self) -> None:
        good = record(login=line(f"{GIT}: wrong password"))
        row = {"mode": "swarm", "distro": "fedora", "variant": "0"}
        changed = {**record(login=line(f"{GIT}: refused")), "row": row, "job": BEFORE}
        for order in ((good, changed), (changed, good)):
            proven, errors, _ = self.judge(*order)
            self.assert_error(errors, GIT, "swarm fedora", "finds nothing")
            self.assertEqual(JOB, proven[GIT][PROBE_LOGIN]["job"])

    def test_a_deploy_nobody_asked_is_reported_as_not_proven(self) -> None:
        broken = {**record(), "apps": {}, "silent": {"node-1: act": "no module"}}
        proven, errors, said = self.judge(broken)
        self.assertEqual(({}, []), (proven, errors))
        self.assertIn(
            "not proven: web-app-gitea#0 compose debian: node-1: act: no module", said
        )
        self.assertIn(f"not proven: {GIT}: no host raised a probe", said)

    def test_a_normal_request_that_finds_an_attack_fails(self) -> None:
        said = record(request=line(f"{GIT}: XSS attempt"))
        self.assert_error(self.judge(said)[1], GIT, "is no attack")

    def test_a_probe_the_application_no_longer_logs_fails(self) -> None:
        gone = record(login={"unread": "no line says so"})
        before = {"probes": {GIT: {PROBE_LOGIN: {"date": "2026-12-01", "job": BEFORE}}}}
        self.assert_error(self.judge(gone, ledger=before)[1], GIT, BEFORE)
        proven, errors, said = self.judge(gone)
        self.assertEqual(({}, []), (proven, errors))
        self.assertIn(f"not proven: {GIT}: {PROBE_LOGIN}: no line says so", said)

    def test_a_probe_nobody_could_raise_is_not_proven_but_no_failure(self) -> None:
        down = record(login={"missing": "no form"})
        before = {"probes": {GIT: {PROBE_LOGIN: {"date": "2026-12-01", "job": BEFORE}}}}
        proven, errors, said = self.judge(down, ledger=before)
        self.assertEqual(({}, []), (proven, errors))
        self.assertIn("no form", said)

    def test_a_changed_log_shows_whatever_deploy_is_read_last(self) -> None:
        gone = record(login={"unread": "no line says so"})
        down = record(login={"missing": "no form"})
        before = {"probes": {GIT: {PROBE_LOGIN: {"date": "2026-12-01", "job": BEFORE}}}}
        for order in ((gone, down), (down, gone)):
            self.assert_error(self.judge(*order, ledger=before)[1], GIT, BEFORE)

    def test_another_deploy_of_the_run_closes_the_gap(self) -> None:
        gone = record(login={"unread": "no line says so"})
        before = {"probes": {GIT: {PROBE_LOGIN: {"date": "2026-12-01", "job": BEFORE}}}}
        shown = record(login=line(f"{GIT}: wrong password"))
        for order in ((gone, shown), (shown, gone)):
            proven, errors, _ = self.judge(*order, ledger=before)
            self.assertEqual([], errors)
            self.assertEqual(JOB, proven[GIT][PROBE_LOGIN]["job"])

    def test_a_red_deploy_proves_nothing(self) -> None:
        red = record(passed=False, request=line(f"{GIT}: a page"))
        self.assertEqual(({}, []), self.judge(red)[:2])
        self.assertEqual({}, live_proofs([red]))
        self.assertEqual("a finding", live_proofs([record()])[GIT]["finding"])
        without = {**record(CLOUD), "findings": None}
        self.assertEqual({}, live_proofs([without]))


if __name__ == "__main__":
    unittest.main()
