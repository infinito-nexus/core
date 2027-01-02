# covers: utils/tests/wazuh/record.py
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from typing import ClassVar

from utils.tests.wazuh import (
    PROBE_ATTACK,
    PROBE_LOGIN,
    PROBE_REQUEST,
    PROBE_SHELL,
    record,
)
from utils.tests.wazuh.record import NO_LINES, UNREAD, job_url, main

GIT, CLOUD, WAZUH = "web-app-gitea", "web-app-nextcloud", "web-app-wazuh"
LINE = {"message": "hello"}


class Cluster:
    """Hosts that answer what a test wrote down for them.

    Args:
        hosts: per host what ``act``, ``collect`` and ``findings`` answer, or
            nothing for a host that does not answer. ``None`` is a host that
            hangs.
    """

    def __init__(self, **hosts: dict) -> None:
        self.hosts = hosts
        self.asked: list[tuple[str, str, dict]] = []

    def __call__(self, argv: list[str], **given: object) -> object:
        host, action = argv[5], argv[-1]
        self.asked.append((host, action, json.loads(given["input"])))
        answers = self.hosts[host]
        if answers is None:
            raise subprocess.TimeoutExpired(argv, given["timeout"])
        if action not in answers:
            return subprocess.CompletedProcess(argv, 1, "", "Traceback\nno such file")
        text = f"a warning\n{json.dumps(answers[action])}\n"
        return subprocess.CompletedProcess(argv, 0, text, "")

    def requests(self, action: str) -> list[dict]:
        return [given for _, asked, given in self.asked if asked == action]


def acted(**raised: dict) -> dict:
    named = {name.replace("_", "-"): said for name, said in raised.items()}
    return {"since": 5, "raised": named}


class RecordCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "debian/lines.json"
        for name in ("PAUSE", "FINDING_SECONDS"):
            changed = unittest.mock.patch.object(record, name, 0)
            changed.start()
            self.addCleanup(changed.stop)

    def record(self, apps: str, cluster: Cluster) -> tuple[int, dict, str]:
        said = io.StringIO()
        arguments = ["--apps", apps, "--source", "/src", "--out", str(self.out)]
        with (
            unittest.mock.patch.object(
                record.Nodes.__init__, "__defaults__", (cluster,)
            ),
            contextlib.redirect_stdout(said),
            contextlib.redirect_stderr(said),
        ):
            code = main([*arguments, *cluster.hosts])
        with self.out.open(encoding="utf-8") as held:
            return code, json.load(held), said.getvalue()


class TestTheRecordedLines(RecordCase):
    def test_each_probe_has_its_line_or_a_reason(self) -> None:
        cluster = Cluster(
            one={
                "act": acted(
                    web_app_gitea={
                        PROBE_REQUEST: "",
                        PROBE_ATTACK: "",
                        PROBE_LOGIN: "why",
                    }
                ),
                "collect": {GIT: {PROBE_REQUEST: LINE}},
                "findings": None,
            }
        )
        code, written, said = self.record(GIT, cluster)
        self.assertEqual(0, code)
        self.assertEqual(
            {
                PROBE_REQUEST: {"line": LINE},
                PROBE_ATTACK: {"unread": UNREAD},
                PROBE_LOGIN: {"missing": "why"},
            },
            written["apps"][GIT],
        )
        (asked,) = cluster.requests("collect")
        self.assertEqual({GIT: [PROBE_ATTACK, PROBE_REQUEST]}, asked["wanted"])
        self.assertEqual({GIT: [PROBE_LOGIN]}, asked["hoped"])
        self.assertIn("not proven", said)

    def test_the_hosts_of_a_cluster_add_up(self) -> None:
        login = acted(web_app_gitea={PROBE_LOGIN: "no answer", PROBE_REQUEST: ""})
        shell = acted(web_app_gitea={PROBE_SHELL: "", PROBE_LOGIN: ""})
        cluster = Cluster(
            one={
                "act": login,
                "collect": {GIT: {PROBE_REQUEST: LINE}},
                "findings": None,
            },
            two={"act": shell, "collect": {GIT: {PROBE_SHELL: LINE}}, "findings": None},
            three={},
        )
        _, written, said = self.record(GIT, cluster)
        self.assertEqual({"missing": NO_LINES}, written["apps"][GIT][PROBE_LOGIN])
        self.assertEqual({"line": LINE}, written["apps"][GIT][PROBE_SHELL])
        self.assertIn("three: act failed: no such file", said)
        second = cluster.requests("collect")[1]
        self.assertEqual({GIT: [PROBE_SHELL, PROBE_LOGIN]}, second["wanted"])

    def test_the_tested_application_has_the_first_turn(self) -> None:
        cluster = Cluster(one={"act": acted()})
        self.record(f"{GIT} {WAZUH}", cluster)
        (asked,) = cluster.requests("act")
        self.assertEqual([GIT, WAZUH], asked["first"])

    def test_a_deploy_nobody_answers_for_says_so_and_stays_green(self) -> None:
        for hosts, why in (({"one": {}}, "no such file"), ({"one": None}, "no answer")):
            with self.subTest(why=why):
                code, written, _ = self.record(GIT, Cluster(**hosts))
                self.assertEqual((0, {}), (code, written["apps"]))
                self.assertIn(why, written["silent"]["one: act"])


class TestTheFindingOfADeploy(RecordCase):
    def deploy(self, apps: str, findings: dict | None, **raised: str) -> tuple:
        probes = {PROBE_REQUEST: "", PROBE_ATTACK: raised.get("attack", "")}
        cluster = Cluster(
            one={
                "act": acted(web_app_gitea=probes, web_app_nextcloud=probes),
                "collect": {},
                "findings": findings,
            }
        )
        code, written, said = self.record(apps, cluster)
        return code, written["passed"], said

    def test_a_deploy_with_wazuh_needs_a_finding_of_its_application(self) -> None:
        title = f"{GIT}: SQL injection attempt"
        code, passed, said = self.deploy(f"{GIT} {WAZUH}", {GIT: title})
        self.assertEqual((0, True), (code, passed))
        self.assertIn(f"{GIT}: {title}", said)
        code, passed, said = self.deploy(f"{GIT} {WAZUH}", {CLOUD: "other"})
        self.assertEqual((1, False), (code, passed))
        self.assertIn(f"found nothing of {GIT}", said)

    def test_a_named_wazuh_that_is_gone_is_no_pass(self) -> None:
        self.assertEqual((1, False), self.deploy(f"{GIT} {WAZUH}", None)[:2])

    def test_wazuh_alone_has_to_see_what_stands_beside_it(self) -> None:
        both = {GIT: "a", CLOUD: "b"}
        self.assertEqual((0, True), self.deploy(WAZUH, both)[:2])
        self.assertEqual((1, False), self.deploy(WAZUH, {GIT: "a"})[:2])
        self.assertEqual((1, False), self.deploy(WAZUH, {}, attack="down")[:2])


class TestTheAddressOfAJob(unittest.TestCase):
    RUN: ClassVar[dict] = {
        "GITHUB_SERVER_URL": "https://ci.example",
        "GITHUB_REPOSITORY": "acme/core",
        "GITHUB_RUN_ID": "7",
    }

    def test_it_leads_to_the_job_or_at_least_to_its_run(self) -> None:
        run = "https://ci.example/acme/core/actions/runs/7"
        self.assertEqual("", job_url({}))
        self.assertEqual(run, job_url(self.RUN))
        self.assertEqual(f"{run}/job/9", job_url({**self.RUN, "WAZUH_JOB_ID": "9"}))


if __name__ == "__main__":
    unittest.main()
