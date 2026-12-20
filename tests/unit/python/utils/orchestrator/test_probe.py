# covers: utils/orchestrator/probe.py
"""Unit test: the load probe measures nothing on the first tick, without a lane
container or engine socket, reads the lane's CPU from the engine's stats
through the socket and nothing else, reports an absent lane once and a refused,
broken-off, stalled or unreadable reading on every tick instead of raising,
returns within its timeout from a stalled engine, and never judges the GPU."""

from __future__ import annotations

import http.server
import json
import os
import socketserver
import tempfile
import threading
import time
import unittest
import unittest.mock as mock
import urllib.parse
from pathlib import Path

from utils.orchestrator import probe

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
TRUNCATED = "truncated"
STALLED = "stalled"
TIMEOUT = 1


class _Engine(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append(self.path)
        status, body = self.server.answers.get(
            urllib.parse.urlsplit(self.path).path, (404, {"message": "no such"})
        )
        if body == STALLED:
            self.server.release.wait()
            return
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw) + 100))
        self.end_headers()
        self.wfile.write(raw)
        if body != TRUNCATED:
            self.wfile.write(b" " * 100)

    def log_message(self, *_args):
        return


class _UnixEngine(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


class TestCpuPercent(unittest.TestCase):
    def test_the_delta_counts_100_per_cpu_like_docker_stats(self) -> None:
        self.assertAlmostEqual(probe.cpu_percent(STATS), 80.0)

    def test_a_stopped_container_without_system_time_is_idle(self) -> None:
        stopped = {
            "cpu_stats": {"cpu_usage": {"total_usage": 0}},
            "precpu_stats": {"cpu_usage": {"total_usage": 0}},
        }
        self.assertEqual(probe.cpu_percent(stopped), 0.0)


class TestLaneLoad(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.socket = str(Path(directory.name) / "engine.sock")
        self.server = _UnixEngine(self.socket, _Engine)
        self.server.requests = []
        self.server.release = threading.Event()
        self.server.answers = {f"/containers/{LANE}/stats": (200, STATS)}
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.release.set)
        reported = mock.patch.object(probe, "REPORTED_ABSENT", set())
        reported.start()
        self.addCleanup(reported.stop)

    def _load(self, previous, container, *, engine_socket=None):
        logged: list[tuple[str, dict]] = []
        result = probe.lane_load(
            previous,
            container=container,
            engine_socket=self.socket if engine_socket is None else engine_socket,
            timeout=TIMEOUT,
            log=lambda event, **fields: logged.append((event, fields)),
        )
        return result, logged

    def _answer(self, status: int, body: object) -> None:
        self.server.answers[f"/containers/{LANE}/stats"] = (status, body)

    def test_the_first_tick_or_no_lane_or_socket_measures_nothing(self) -> None:
        for previous, container, engine_socket in (
            (None, LANE, None),
            (STAT, None, None),
            (STAT, LANE, ""),
        ):
            with self.subTest(previous=previous, container=container):
                (stat, pair, accelerated), _ = self._load(
                    previous, container, engine_socket=engine_socket
                )
                self.assertTrue(stat.startswith("cpu "))
                self.assertEqual((pair, accelerated), (None, False))
        self.assertEqual(self.server.requests, [])

    def test_the_lane_cpu_is_read_from_the_engine_stats(self) -> None:
        (_, pair, accelerated), logged = self._load(STAT, LANE)
        self.assertIsNotNone(pair)
        self.assertAlmostEqual(pair[1].cpu, 80.0 / os.cpu_count())
        self.assertEqual((accelerated, logged), (False, []))
        self.assertEqual(
            self.server.requests, [f"/containers/{LANE}/stats?stream=false"]
        )

    def _ticks(self, statuses: tuple[int, ...]) -> list[tuple[str, dict]]:
        logged: list[tuple[str, dict]] = []
        for status in statuses:
            self._answer(status, STATS if status == 200 else {})
            (_, pair, _), tick = self._load(STAT, LANE)
            self.assertEqual(pair is None, status != 200)
            logged.extend(tick)
        return logged

    def test_a_refused_read_is_logged_on_every_tick(self) -> None:
        refused = ("load_unreadable", {"error": "EngineError", "status": 403})
        self.assertEqual(self._ticks((403, 403)), [refused, refused])

    def test_an_absent_lane_is_reported_once_until_it_returns(self) -> None:
        absent = ("lane_absent", {"container": LANE})
        self.assertEqual(self._ticks((404, 404, 200, 404, 404)), [absent, absent])

    def test_an_unreachable_socket_is_logged_not_raised(self) -> None:
        absent = self.socket + ".absent"
        (_, pair, _), logged = self._load(STAT, LANE, engine_socket=absent)
        self.assertIsNone(pair)
        self.assertEqual(
            logged, [("load_unreadable", {"error": "EngineError", "status": None})]
        )

    def test_an_answer_that_breaks_off_mid_body_is_logged_not_raised(self) -> None:
        self._answer(200, TRUNCATED)
        (_, pair, _), logged = self._load(STAT, LANE)
        self.assertIsNone(pair)
        self.assertEqual(
            logged, [("load_unreadable", {"error": "EngineError", "status": None})]
        )

    def test_a_stalled_engine_returns_within_the_timeout(self) -> None:
        self._answer(200, STALLED)
        started = time.monotonic()
        (_, pair, _), logged = self._load(STAT, LANE)
        self.assertLess(time.monotonic() - started, TIMEOUT + 2)
        self.assertIsNone(pair)
        self.assertEqual(
            logged, [("load_unreadable", {"error": "EngineError", "status": None})]
        )

    def test_an_unreadable_reading_is_logged_not_raised(self) -> None:
        self._answer(200, {"cpu_stats": {}})
        (_, pair, accelerated), logged = self._load(STAT, LANE)
        self.assertEqual((pair, accelerated), (None, False))
        self.assertEqual(logged, [("load_unreadable", {"error": "KeyError"})])

    def test_the_gpu_is_never_judged_even_on_an_accelerated_host(self) -> None:
        with mock.patch.dict(os.environ, {"INFINITO_GPU_COUNT": "all"}):
            (_, pair, accelerated), _ = self._load(STAT, LANE)
        self.assertEqual((pair[0].gpu, pair[1].gpu, accelerated), (0.0, 0.0, False))


if __name__ == "__main__":
    unittest.main()
