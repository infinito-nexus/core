from __future__ import annotations

import importlib.util
import os
import subprocess
import unittest
import unittest.mock

from utils.cache.files import PROJECT_ROOT
from utils.networks.reachability import TOR, network

SUFFIX = network(TOR).suffix
ENV = {"ONION_SUFFIX": SUFFIX, "TOR_SOCKS": "127.0.0.1:9050"}
ANSWER = subprocess.CompletedProcess([], 0, b"body\n200 0.5 ", b"")
UNREACHED = subprocess.CompletedProcess(
    [], 28, b"", b"curl: (28) Connection timed out after 60002 milliseconds"
)
UNANSWERED = subprocess.CompletedProcess(
    [], 28, b"", b"curl: (28) Operation timed out after 60002 milliseconds"
)


def _load_crawlers():
    path = PROJECT_ROOT / "roles/web-app-gitea/tests/e2e/cli/crawlers.py"
    spec = importlib.util.spec_from_file_location("gitea_crawlers", str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CRAWLERS = _load_crawlers()


def _proxy_of(call: unittest.mock._Call) -> str:
    return call.kwargs["input"].decode().split('proxy = "')[1]


@unittest.mock.patch.dict(os.environ, ENV)
class TestOnionCircuit(unittest.TestCase):
    def _fetch(self, *outcomes, times: int):
        with unittest.mock.patch.object(
            CRAWLERS.subprocess, "run", side_effect=outcomes
        ) as run:
            site = CRAWLERS.Site(f"http://tea.node{SUFFIX}")
            answers = [site.fetch("/page") for _ in range(times)]
        return run, answers

    def test_a_thread_keeps_its_circuit(self) -> None:
        run, _ = self._fetch(ANSWER, ANSWER, times=2)
        first, second = map(_proxy_of, run.call_args_list)
        self.assertEqual(first, second)

    def test_an_unbuilt_circuit_is_left_for_a_new_one(self) -> None:
        run, (answer,) = self._fetch(UNREACHED, ANSWER, times=1)
        first, second = map(_proxy_of, run.call_args_list)
        self.assertEqual(answer.status, 200)
        self.assertNotEqual(first, second)

    def test_a_site_that_does_not_answer_still_fails(self) -> None:
        with self.assertRaises(SystemExit):
            self._fetch(UNANSWERED, ANSWER, times=1)

    def test_a_second_unbuilt_circuit_fails(self) -> None:
        with self.assertRaises(SystemExit):
            self._fetch(UNREACHED, UNREACHED, ANSWER, times=1)


if __name__ == "__main__":
    unittest.main()
