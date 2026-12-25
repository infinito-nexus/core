# covers: roles/svc-ai-agent-orchestrator/files/python/measured_load.py utils/orchestrator/**
from __future__ import annotations

import sys
import unittest
import unittest.mock as mock

from utils.cache.files import PROJECT_ROOT
from utils.orchestrator.load import Load

sys.path.insert(0, str(PROJECT_ROOT / "roles/svc-ai-agent-orchestrator/files/python"))

import measured_load

CONTAINER = "lane"
ENGINE_SOCKET = "/run/engine.sock"
STAT = "cpu 1 2 3 4 5 6 7 8"
NEXT_STAT = "cpu 2 3 4 5 6 7 8 9"
PAIR = (Load(cpu=42.5, gpu=0.0), Load(cpu=0.0, gpu=0.0))
FIGURES = {"available": True, "host_cpu": 42.5, "lane_cpu": 0.0}


def _reason(text: str) -> dict:
    """Args:
        text: why there is no reading.

    Returns:
        What ``status`` answers for it.
    """
    return {"available": False, "reason": text}


class TestMeasuredLoad(unittest.TestCase):
    def setUp(self) -> None:
        patched = mock.patch.object(measured_load.probe, "lane_load")
        self.lane_load = patched.start()
        self.addCleanup(patched.stop)

    def _load(self, *, container, engine_socket):
        return measured_load.MeasuredLoad(
            container, engine_socket, 15, mock.sentinel.log
        )

    def test_a_tick_hands_the_probe_its_settings_and_returns_its_answer(self) -> None:
        self.lane_load.return_value = (NEXT_STAT, PAIR, False)
        self.assertEqual(
            self._load(container=CONTAINER, engine_socket=ENGINE_SOCKET).tick(STAT),
            (NEXT_STAT, PAIR, False),
        )
        self.lane_load.assert_called_once_with(
            STAT,
            container=CONTAINER,
            engine_socket=ENGINE_SOCKET,
            timeout=15,
            log=mock.sentinel.log,
        )

    def test_a_reading_is_named_even_where_a_figure_is_zero(self) -> None:
        load = self._load(container=CONTAINER, engine_socket=ENGINE_SOCKET)
        self.lane_load.return_value = (NEXT_STAT, PAIR, False)
        load.tick(STAT)
        self.assertEqual(load.status(), FIGURES)

    def test_each_missing_setting_is_the_reason(self) -> None:
        for missing in (None, ""):
            with self.subTest(missing=missing):
                self.assertEqual(
                    self._load(container=CONTAINER, engine_socket=missing).status(),
                    _reason("ENGINE_SOCKET is not set"),
                )
                self.assertEqual(
                    self._load(container=missing, engine_socket=ENGINE_SOCKET).status(),
                    _reason("INFINITO_INFRA_RUNNER_CONTAINER is not set"),
                )

    def test_a_tick_without_a_reading_drops_the_figures_of_the_one_before(self) -> None:
        load = self._load(container=CONTAINER, engine_socket=ENGINE_SOCKET)
        self.lane_load.side_effect = [
            (NEXT_STAT, PAIR, False),
            (NEXT_STAT, None, False),
        ]
        load.tick(STAT)
        load.tick(STAT)
        self.assertEqual(load.status(), _reason("no reading at the last tick"))

    def test_a_failing_tick_drops_the_figures_and_still_raises(self) -> None:
        load = self._load(container=CONTAINER, engine_socket=ENGINE_SOCKET)
        self.lane_load.side_effect = [(NEXT_STAT, PAIR, False), OSError("no /proc")]
        load.tick(STAT)
        with self.assertRaises(OSError):
            load.tick(STAT)
        self.assertEqual(load.status(), _reason("no reading at the last tick"))


if __name__ == "__main__":
    unittest.main()
