# covers: roles/web-app-wazuh/files/python/script.py roles/web-app-wazuh/meta/services.yml roles/svc-prx-openresty/meta/services.yml roles/web-app-wazuh/files/wazuh/rules/**
from __future__ import annotations

import io
import json
import re
import runpy
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from utils.cache.yaml import load_yaml_any
from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.roles.applications.wazuh.rulebook import entries_of
from utils.roles.applications.wazuh.texts import TOLD
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-wazuh/files/python/script.py"
APPLICATION, INDEXER = "web-app-wazuh", "indexer-1"
ATTACK = "https://wazuh.test/?file=/etc/passwd"


class Host:
    """A host whose front proxy and indexer answer as they are told.

    Args:
        after: how many looks it takes until the finding is there.
        faults: per program the reason it ends with.
    """

    def __init__(self, after: int = 1, **faults: str) -> None:
        self.after = after
        self.faults = faults
        self.attacked: list[str] = []
        self.options: list[str] = []
        self.asked: list[tuple[str, dict]] = []

    def __call__(self, command, **options):
        program = Path(command[0]).name
        if program in self.faults:
            return subprocess.CompletedProcess(command, 7, "", self.faults[program])
        said = getattr(self, program.replace("-", "_"))(command, options)
        return subprocess.CompletedProcess(command, 0, said, "")

    def openssl(self, _command, _options) -> str:
        return ""

    def curl(self, command, _options) -> str:
        self.attacked.append(command[-1])
        self.options += command[1:-1]
        return ""

    def resolve_container_id(self, command, _options) -> str:
        return "-".join(command[1:]) + "\n"

    def container(self, command, options) -> str:
        self.asked.append((command[3], json.loads(options["input"])))
        found = int(len(self.asked) >= self.after)
        return json.dumps({"hits": {"total": {"value": found}}})


class TestAnAttackWazuhHasToFind(unittest.TestCase):
    def check(self, host: Host, **changes: object) -> tuple[int, str]:
        """
        Args:
            host: what the programs of the host do.
            changes: settings that differ from the usual ones.

        Returns:
            The exit code of the unit and what it printed.
        """
        settings = {
            "attack": ATTACK,
            "application": APPLICATION,
            "seconds": 60,
            "pause": 20,
            "container": [INDEXER],
            "search": ["search"],
            **changes,
        }
        printed, clock = io.StringIO(), [0.0]

        def sleep(seconds: float) -> None:
            clock[0] += seconds

        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "listener.pem").touch()
            given = Path(folder) / "settings.json"
            given.write_text(json.dumps(settings))
            with (
                patch("sys.argv", [str(SCRIPT), folder, "30", "--finding", str(given)]),
                patch("subprocess.run", host),
                patch("time.monotonic", lambda: clock[0]),
                patch("time.sleep", sleep),
                redirect_stdout(printed),
                self.assertRaises(SystemExit) as ended,
            ):
                runpy.run_path(str(SCRIPT), run_name="__main__")
        return ended.exception.code, printed.getvalue()

    def test_a_finding_that_takes_a_moment_is_no_fault(self) -> None:
        host, before = Host(after=3), int(time.time())
        self.assertEqual(0, self.check(host)[0])
        self.assertEqual([ATTACK], host.attacked)
        (name, query), *_ = host.asked
        self.assertEqual(INDEXER, name)
        application, since, named = query["query"]["bool"]["filter"]
        self.assertEqual({"term": {"service.name": APPLICATION}}, application)
        self.assertGreaterEqual(since["range"]["event.start"]["gte"], before * 1000)
        self.assertIn("host", named["exists"]["field"])

    def test_the_attack_stays_on_this_host_and_a_name_of_tor_is_allowed(self) -> None:
        onion = f"http://wazuh.{'a' * 56}.onion"
        for origin, port in (("https://wazuh.test", 443), (onion, 80)):
            with self.subTest(origin=origin):
                host = Host()
                self.assertEqual(0, self.check(host, attack=f"{origin}/?x=1")[0])
                name = origin.partition("//")[2]
                self.assertIn(f"{name}:{port}:127.0.0.1:{port}", host.options)
                self.assertNotIn("--resolve", host.options)

    def test_a_missing_finding_fails_the_unit(self) -> None:
        code, printed = self.check(Host(after=99))
        self.assertEqual(1, code)
        self.assertIn(ATTACK, printed)

    def test_the_reason_is_named_when_a_part_does_not_answer(self) -> None:
        for program in ("curl", "container"):
            with self.subTest(program=program):
                code, printed = self.check(Host(**{program: "connection refused"}))
                self.assertEqual(1, code)
                self.assertIn("connection refused", printed)

    def test_a_swarm_task_is_looked_up_each_time(self) -> None:
        host = Host()
        words = ["/usr/bin/resolve-container-id", "wazuh", "indexer"]
        self.assertEqual(0, self.check(host, container=words)[0])
        self.assertEqual("wazuh-indexer", host.asked[0][0])

    def test_a_certificate_that_ends_does_not_hide_a_missing_finding(self) -> None:
        code, printed = self.check(Host(after=99, openssl="ends"))
        self.assertEqual(1, code)
        self.assertIn("listener.pem", printed)
        self.assertIn(ATTACK, printed)


class TestTheAttackItself(unittest.TestCase):
    def declared(self, role: str) -> dict:
        path = PROJECT_ROOT / "roles" / role / ROLE_FILE_META_SERVICES
        return load_yaml_any(str(path))

    def test_the_front_proxy_names_it_and_no_message_is_sent(self) -> None:
        path = self.declared(WATCHER)["manager"]["messages"]["test"]["path"]
        classes = self.declared("svc-prx-openresty")["openresty"]["request_classes"]
        named = [
            name
            for name, expressions in classes.items()
            if any(re.search(one, path, re.IGNORECASE) for one in expressions)
        ]
        self.assertTrue(named)
        levels = [
            entry.level
            for entry in entries_of(PROJECT_ROOT / "roles")
            if entry.role == WATCHER
            and not entry.counts
            and {"event.action": named[0]} in entry.body["detection"].values()
        ]
        self.assertTrue(levels)
        self.assertFalse(set(levels) & set(TOLD))


if __name__ == "__main__":
    unittest.main()
