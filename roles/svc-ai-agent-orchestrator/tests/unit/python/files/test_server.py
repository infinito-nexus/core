# covers: roles/svc-ai-agent-orchestrator/files/python/** utils/orchestrator/** agents/routines/**
"""Unit test: the server starts without an engine socket, answers every other
request as with one and names the load as not available instead of as a figure;
with a socket that answers it names the measured load, and a socket that does
not answer stays the logged error of every tick."""

from __future__ import annotations

import http.client
import http.server
import importlib.util
import json
import os
import socketserver
import sys
import tempfile
import threading
import unittest
import unittest.mock as mock
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

FILES_DIR = PROJECT_ROOT / "roles/svc-ai-agent-orchestrator/files/python"
KEY = "management-key"
LANE = "infinito-infra-runner"
STAT = "cpu 1 2 3 4 5 6 7 8"
STATS = {
    "cpu_stats": {
        "cpu_usage": {"total_usage": 1_200},
        "system_cpu_usage": 11_000,
        "online_cpus": 4,
    },
    "precpu_stats": {"cpu_usage": {"total_usage": 1_000}, "system_cpu_usage": 10_000},
}
LANE_PERCENT = 80.0
READS = ("/health", "/openapi.json", "/status", "/routines", "/audit", "/unknown")
NOT_SET = {"available": False, "reason": "ENGINE_SOCKET is not set"}
NO_READING = {"available": False, "reason": "no reading at the last tick"}
UNREACHABLE = ("load_unreadable", {"error": "EngineError", "status": None})


class _Engine(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps(STATS).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        return


class _UnixEngine(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


class _LoopEndError(Exception):
    pass


class _ServerCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.socket = str(self.directory / "engine.sock")

    def _load(self, **overrides: str):
        """Import the server as the container starts it, its events collected in
        ``self.logged``.

        Args:
            overrides: environment keys added to the ones every deploy sets.
        """
        env = {
            "PATH": os.environ["PATH"],
            "ORCHESTRATOR_PORT": "0",
            "ORCHESTRATOR_KEY": KEY,
            "ORCHESTRATOR_ALIAS": "agent-orchestrator",
            "ORCHESTRATOR_STATE_DIR": str(self.directory),
            "ORCHESTRATOR_LOCK_DIR": str(self.directory / "locks"),
            "WEBHOOK_SECRET": "webhook-secret",
            "PUBLICLY_REACHABLE": "true",
            "POLL_INTERVAL": "120",
            "PROBE_TIMEOUT": "1",
            "REQUEST_TIMEOUT": "1",
            "CRON_ENTRIES": "[]",
            "CHANNELS": "[]",
            "AGENTS": "{}",
            "BOARD_URL": "https://board.example",
            "INFINITO_INFRA_RUNNER_CONTAINER": LANE,
            **overrides,
        }
        environ = mock.patch.dict(os.environ, env, clear=True)
        environ.start()
        self.addCleanup(environ.stop)
        spec = importlib.util.spec_from_file_location(
            "orchestrator_server", FILES_DIR / "server.py"
        )
        module = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, "path", [str(FILES_DIR), *sys.path]):
            spec.loader.exec_module(module)
        self.logged: list[tuple[str, dict]] = []
        module.log = lambda event, **fields: self.logged.append((event, fields))
        module.LOAD.log = module.log
        return module

    def _serve_engine(self) -> None:
        engine = _UnixEngine(self.socket, _Engine)
        threading.Thread(target=engine.serve_forever, daemon=True).start()
        self.addCleanup(engine.server_close)
        self.addCleanup(engine.shutdown)

    def _answers(self, module) -> dict[str, tuple[int, dict]]:
        """Args:
            module: the imported server.

        Returns:
            Status and body of every path in ``READS``, asked over HTTP.
        """
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        answers = {}
        try:
            for path in READS:
                connection = http.client.HTTPConnection(
                    *server.server_address, timeout=10
                )
                connection.request(
                    "GET", path, headers={"Authorization": f"Bearer {KEY}"}
                )
                response = connection.getresponse()
                answers[path] = (response.status, json.load(response))
                connection.close()
        finally:
            server.shutdown()
            server.server_close()
        return answers

    def _status_load(self, module) -> dict:
        status, body = self._answers(module)["/status"]
        self.assertEqual(status, 200)
        return body["load"]

    def _tick(self, module, ticks: int) -> list:
        """Args:
            module: the imported server.
            ticks: how many ticks the cron loop runs.

        Returns:
            The load sample each tick hands the scheduler.
        """
        with (
            mock.patch.object(
                module.time, "sleep", side_effect=[*[None] * ticks, _LoopEndError]
            ),
            mock.patch.object(module.scheduler, "tick", return_value={}) as tick,
            self.assertRaises(_LoopEndError),
        ):
            module.cron_loop()
        return [call.kwargs["sample"] for call in tick.call_args_list]


class TestWithoutTheSetting(_ServerCase):
    def test_the_load_is_named_not_available_and_judged_by_no_tick(self) -> None:
        for overrides in ({}, {"ENGINE_SOCKET": ""}):
            with self.subTest(overrides=overrides):
                module = self._load(**overrides)
                self.assertEqual(self._tick(module, 2), [None, None])
                self.assertEqual(self._status_load(module), NOT_SET)
                self.assertEqual(self.logged, [])

    def test_every_other_answer_is_the_one_with_a_socket(self) -> None:
        self._serve_engine()
        measured = self._answers(self._load(ENGINE_SOCKET=self.socket))
        without = self._answers(self._load())
        for answers in (measured, without):
            del answers["/status"][1]["load"]
        self.assertEqual(without, measured)
        self.assertEqual(
            {path: status for path, (status, _) in without.items()},
            {**dict.fromkeys(READS, 200), "/unknown": 404},
        )


class TestWithASocketThatAnswers(_ServerCase):
    def test_the_measured_load_is_named_and_judged(self) -> None:
        self._serve_engine()
        module = self._load(ENGINE_SOCKET=self.socket)
        self.assertEqual(self._status_load(module), NO_READING)
        first, (host, lane) = self._tick(module, 2)
        self.assertIsNone(first)
        self.assertAlmostEqual(lane.cpu, LANE_PERCENT / os.cpu_count(), places=2)
        self.assertEqual(
            self._status_load(module),
            {"available": True, "host_cpu": host.cpu, "lane_cpu": lane.cpu},
        )
        self.assertEqual(self.logged, [])


class TestWithASocketThatDoesNotAnswer(_ServerCase):
    def test_every_measuring_tick_logs_the_error(self) -> None:
        module = self._load(ENGINE_SOCKET=self.socket)
        self.assertEqual(self._tick(module, 3), [None] * 3)
        self.assertEqual(self.logged, [UNREACHABLE] * 2)
        self.assertEqual(self._status_load(module), NO_READING)


if __name__ == "__main__":
    unittest.main()
