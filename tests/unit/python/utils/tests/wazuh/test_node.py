# covers: utils/tests/wazuh/node.py utils/tests/wazuh/relay.py
from __future__ import annotations

import io
import json
import re
import subprocess
import tempfile
import unittest
import unittest.mock
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar, Self

from tests.utils.wazuh.relay import PROXY, access
from utils.tests.wazuh import (
    PROBE_ATTACK,
    PROBE_CVE,
    PROBE_LOGIN,
    PROBE_REQUEST,
    PROBE_SHELL,
    node,
)
from utils.tests.wazuh.node import NO_SHELL, NO_TIME, Host, host_names, message_of
from utils.tests.wazuh.sign_in import NO_ANSWER

GIT, CLOUD, DATABASE = "web-app-gitea", "web-app-nextcloud", "svc-db-openldap"
NAMES = {"git.example": GIT, "cloud.example": CLOUD}
IMAGES = {GIT: "gitea/gitea:1.25", DATABASE: "bitnami/openldap:2.6"}
FORM = '<form><input name="user"><input type="password" name="key"></form>'
REFUSED = (
    "2026/12/29 08:26:40 routers/web/auth/auth.go:1:SignInPost() [W] Failed "
    "authentication attempt for probe-1 from 203.0.113.7:4711: user does not exist"
)
TABLE = """map $status $infinito_other {
    "a.example" "nothing";
}
map $server_name $infinito_app {
    default "";
    "git.example" "web-app-gitea";
    "cloud.example" "web-app-nextcloud";
}
"""


class Machine:
    """A host with containers, a front proxy, a journal and an indexer.

    ``down`` answers no request, ``bare`` has no shell, ``silent`` writes no
    line about a refused password.
    """

    def __init__(self) -> None:
        self.containers = {f"id-{name}": name for name in (GIT, DATABASE)}
        self.down: set[str] = set()
        self.bare: set[str] = set()
        self.silent: set[str] = set()
        self.events: list[dict] = []
        self.lines: list[tuple[str, str]] = []
        self.indexer = ""
        self.asked: dict = {}

    def run(self, *argv: str, given: str = "") -> subprocess.CompletedProcess[str]:
        if argv[0] == "curl":
            return self.visit(argv)
        if argv[1] == "ps":
            rows = [
                f"{key}\t{IMAGES.get(name, 'wazuh/wazuh-indexer:5.0.0')}\t{name}"
                for key, name in self.containers.items()
            ]
            return self.done("\n".join([*rows, "id-other\tother\t"]))
        if argv[1] == "events":
            since, until = (
                int(argv[argv.index(name) + 1]) for name in ("--since", "--until")
            )
            told = [one for one in self.events if since <= one["time"] <= until]
            return self.done("\n".join(map(json.dumps, told)))
        key = argv[3]
        if argv[4] == "curl":
            self.asked = json.loads(given)
            return self.done(self.indexer, 0 if self.indexer else 7)
        name = self.containers[key]
        if name in self.bare:
            return self.done("", 127)
        labels = {node.shared_logging()["DOCKER_LOG_LABEL"]: name, "name": name}
        self.events.append(
            {
                "Action": f"exec_start: {argv[4]}",
                "time": node.time.time(),
                "Actor": {"ID": key, "Attributes": {**labels, "image": IMAGES[name]}},
            }
        )
        return self.done("")

    def visit(self, argv: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        url = argv[-1]
        name = NAMES[re.match(r"https://([^/]+)/", url)[1]]
        if name in self.down:
            return self.done("", 7)
        given = "--data-urlencode" in argv
        kind = "sqli" if "?" in url and not given else "-"
        way = "POST" if given else "GET"
        self.lines.append((PROXY, access(name, f"{way} / HTTP/1.1", kind)))
        if given and name not in self.silent:
            self.lines.append((name, REFUSED))
        Path(argv[argv.index("--output") + 1]).write_text(FORM)
        return self.done(f"200 {url}\n")

    @staticmethod
    def done(text: str, code: int = 0) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], code, text, "")

    def journal(self, *_: object, **__: object) -> Machine:
        now = f"{datetime.now(UTC).timestamp() * 10**6:.0f}"
        shown = [
            {"SYSLOG_IDENTIFIER": tag, "MESSAGE": text, "__REALTIME_TIMESTAMP": now}
            for tag, text in [("kernel", "hello"), *self.lines]
        ]
        shown.append({"MESSAGE": "no tag", "__REALTIME_TIMESTAMP": now})
        self.stdout = io.StringIO("\n".join(map(json.dumps, shown)))
        return self

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return


class HostCase(unittest.TestCase):
    def setUp(self) -> None:
        self.machine = Machine()
        self.host = Host(self.machine.run, NAMES)
        for target, name, value in (
            (node.subprocess, "Popen", self.machine.journal),
            (node.Watcher, "inspect", lambda *_: {}),
            (node, "PAUSE", 0),
        ):
            changed = unittest.mock.patch.object(target, name, value)
            changed.start()
            self.addCleanup(changed.stop)

    def act(self, *first: str, seconds: int = 60) -> dict:
        return self.host.act(
            {
                "seconds": seconds,
                "account": "probe-1",
                "password": "x",
                "first": first,
            }
        )

    def collect(self, acted: dict, *hoped: tuple[str, str]) -> dict:
        wanted = {
            name: [probe for probe, why in said.items() if not why]
            for name, said in acted["raised"].items()
        }
        return self.host.collect(
            {
                "seconds": 0.2,
                "since": acted["since"],
                "wanted": wanted,
                "hoped": {name: [probe] for name, probe in hoped},
            }
        )


class TestTheProbes(HostCase):
    def test_every_application_of_the_host_is_asked_what_it_can_answer(self) -> None:
        raised = self.act()["raised"]
        self.assertEqual({GIT, CLOUD, DATABASE}, raised.keys())
        self.assertEqual({""}, set(raised[GIT].values()))
        self.assertEqual(
            {PROBE_REQUEST, PROBE_ATTACK, PROBE_LOGIN, PROBE_SHELL, PROBE_CVE},
            raised[GIT].keys(),
        )
        self.assertNotIn(PROBE_SHELL, raised[CLOUD])
        self.assertEqual(
            {PROBE_REQUEST, PROBE_SHELL, PROBE_CVE}, raised[DATABASE].keys()
        )

    def test_the_name_of_the_tor_network_is_left_to_tor(self) -> None:
        onion = {f"git.{'a' * 56}.onion": GIT}
        self.assertEqual(
            "https://git.example/", Host(self.machine.run, onion | NAMES).address(GIT)
        )

    def test_the_tested_application_comes_first_and_the_late_ones_say_so(self) -> None:
        self.assertEqual(CLOUD, next(iter(self.act(CLOUD)["raised"])))
        late = self.act(seconds=-1)["raised"]
        self.assertEqual({GIT, CLOUD, DATABASE}, late.keys())
        self.assertEqual(
            {NO_TIME}, {why for said in late.values() for why in said.values()}
        )
        self.assertIn(PROBE_LOGIN, late[GIT])

    def test_what_cannot_be_raised_says_why(self) -> None:
        self.machine.down.add(CLOUD)
        self.machine.bare.add(DATABASE)
        raised = self.act()["raised"]
        self.assertEqual({NO_ANSWER}, set(raised[CLOUD].values()))
        self.assertEqual(NO_SHELL, raised[DATABASE][PROBE_SHELL])


class TestTheLines(HostCase):
    def test_every_probe_leaves_the_line_the_agent_would_send(self) -> None:
        found = self.collect(self.act())
        self.assertEqual(
            {PROBE_REQUEST, PROBE_ATTACK, PROBE_LOGIN, PROBE_SHELL, PROBE_CVE},
            found[GIT].keys(),
        )
        for probe, facts in (
            (PROBE_ATTACK, {"event": "sqli", "source": PROXY}),
            (PROBE_LOGIN, {"event": "sign-in", "outcome": "failure", "source": GIT}),
            (PROBE_SHELL, {"event": "container-shell", "image": IMAGES[GIT]}),
            (PROBE_CVE, {"event": "critical-vulnerability", "image": IMAGES[GIT]}),
        ):
            with self.subTest(probe=probe):
                sent = found[GIT][probe]["infinito"]
                self.assertEqual(facts, {key: sent.get(key) for key in facts})
        self.assertNotIn("event", found[GIT][PROBE_REQUEST]["infinito"])
        self.assertEqual(PROXY, found[CLOUD][PROBE_REQUEST]["infinito"]["source"])

    def test_an_application_without_an_address_shows_a_line_of_its_own(self) -> None:
        acted = self.act()
        self.assertNotIn(PROBE_REQUEST, self.collect(acted)[DATABASE])
        self.machine.lines.append((DATABASE, "slapd starting"))
        found = self.collect(acted)[DATABASE]
        self.assertEqual("slapd starting", found[PROBE_REQUEST]["message"])

    def test_a_shell_of_any_part_of_a_second_is_found(self) -> None:
        for now in (1000.2, 1000.8):
            with (
                self.subTest(now=now),
                unittest.mock.patch.object(node.time, "time", return_value=now),
            ):
                self.assertIn(PROBE_SHELL, self.collect(self.act())[GIT])

    def test_a_line_the_agent_keeps_back_is_none(self) -> None:
        acted = self.act()
        self.machine.lines = [(PROXY, access(GIT, "GET / HTTP/1.1")[:-20])]
        self.assertNotIn(PROXY, self.collect(acted, (PROXY, PROBE_REQUEST)))

    def test_a_refusal_nobody_logs_stays_missing(self) -> None:
        self.machine.silent.add(GIT)
        self.assertNotIn(PROBE_LOGIN, self.collect(self.act())[GIT])

    def test_a_wrong_password_of_another_test_counts_too(self) -> None:
        self.machine.lines.append((CLOUD, "not yet"))
        acted = self.act()
        acted["raised"][GIT][PROBE_LOGIN] = "no form"
        self.assertNotIn(PROBE_LOGIN, self.collect(acted)[GIT])
        self.assertIn(PROBE_LOGIN, self.collect(acted, (GIT, PROBE_LOGIN))[GIT])

    def test_a_message_of_bytes_is_text(self) -> None:
        self.assertEqual("ä", message_of({"MESSAGE": list("ä".encode())}))
        self.assertEqual("", message_of({"MESSAGE": None}))


class TestWhatWazuhFound(HostCase):
    ASKED: ClassVar[dict] = {"since": 12.5, "applications": [GIT, CLOUD]}

    def test_a_host_without_wazuh_has_nothing_to_say(self) -> None:
        self.assertIsNone(self.host.findings(self.ASKED))

    def test_a_silent_indexer_found_nothing_yet(self) -> None:
        self.machine.containers["id-indexer"] = "web-app-wazuh"
        self.assertEqual({}, self.host.findings(self.ASKED))

    def test_each_application_with_a_finding_is_named(self) -> None:
        self.machine.containers["id-indexer"] = "web-app-wazuh"
        title = f"{GIT}: SQL injection attempt"
        buckets = [
            {"key": GIT, "title": {"buckets": [{"key": title}]}},
            {"key": CLOUD, "title": {"buckets": []}},
        ]
        self.machine.indexer = json.dumps(
            {"aggregations": {"application": {"buckets": buckets}}}
        )
        self.assertEqual({GIT: title}, self.host.findings(self.ASKED))
        since, names = self.machine.asked["query"]["bool"]["filter"]
        self.assertEqual({"@timestamp": {"gte": 12500}}, since["range"])
        self.assertEqual({"service.name": [GIT, CLOUD]}, names["terms"])


class TestTheNamesOfTheHost(unittest.TestCase):
    def test_the_table_of_the_front_proxy_names_the_applications(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fields.conf"
            self.assertEqual({}, host_names(path))
            path.write_text(TABLE)
            self.assertEqual(NAMES, host_names(path))


if __name__ == "__main__":
    unittest.main()
