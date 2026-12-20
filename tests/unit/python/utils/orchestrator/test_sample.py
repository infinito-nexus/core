# covers: agents/roles/translator/cron.yml
"""Unit test: the host and lane load parsed from fixture ``/proc/stat`` and
``docker stats`` outputs; the day rule judges the rest of the system, so a busy
translation lane on an otherwise idle host is not paused, and the GPU is never
sampled."""

from __future__ import annotations

import json
import unittest
from datetime import UTC, datetime

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.orchestrator.load import Load
from utils.orchestrator.sample import cpu_percent, lane_cpu, lane_sample
from utils.orchestrator.scheduler import tick

LANE = "infinito-tools-lane"
STAT_BEFORE = "cpu  0 0 0 0 0 0 0 0 0 0\ncpu0 0 0 0 0 0 0 0 0 0 0\nintr 1\n"
STAT_AFTER = "cpu  900 0 70 20 10 0 0 0 0 0\ncpu0 900 0 70 20 10 0 0 0 0 0\nintr 9\n"
STATS = "\n".join(
    json.dumps({"Name": name, "CPUPerc": cpu, "MemPerc": "1.00%"})
    for name, cpu in ((LANE, "1504.00%"), ("web-app-gitea", "16.00%"))
)
CPUS = 16
TRANSLATOR = [
    {**entry, "role": "translator"}
    for entry in load_yaml_any(
        str(PROJECT_ROOT / "agents" / "roles" / "translator" / "cron.yml"),
        default_if_missing=[],
    )
]
DAY = datetime(2026, 11, 10, 12, 10, tzinfo=UTC)


def _pair(container: str = LANE) -> tuple[Load, Load]:
    return lane_sample(
        stat_before=STAT_BEFORE,
        stat_after=STAT_AFTER,
        stats=STATS,
        container=container,
        cpus=CPUS,
    )


def _day_action(pair: tuple[Load, Load]) -> dict[str, str]:
    return tick(
        TRANSLATOR,
        DAY,
        sample=pair,
        accelerated=False,
        gate_locked=False,
        held=frozenset(),
        blocked=frozenset(),
    )


class TestHost(unittest.TestCase):
    def test_the_cpu_share_between_two_reads(self) -> None:
        self.assertAlmostEqual(cpu_percent(STAT_BEFORE, STAT_AFTER), 97.0)

    def test_no_elapsed_time_is_no_load(self) -> None:
        self.assertEqual(cpu_percent(STAT_AFTER, STAT_AFTER), 0.0)


class TestLane(unittest.TestCase):
    def test_the_lane_cpu_is_a_share_of_the_whole_host(self) -> None:
        self.assertEqual(lane_cpu(STATS, LANE, CPUS), 94.0)

    def test_a_lane_that_is_not_running_has_no_load(self) -> None:
        self.assertEqual(lane_cpu(STATS, "other", CPUS), 0.0)

    def test_the_pair_of_one_tick_samples_no_gpu(self) -> None:
        host, lane = _pair()
        self.assertAlmostEqual(host.cpu, 97.0)
        self.assertEqual(host.gpu, 0.0)
        self.assertEqual(lane, Load(cpu=94.0, gpu=0.0))


class TestDayRuleOverTheSample(unittest.TestCase):
    def test_a_busy_lane_on_an_idle_rest_of_the_system_is_not_paused(self) -> None:
        self.assertEqual(_day_action(_pair()), {"translate": "start"})

    def test_red_fixture_without_the_lane_sample_the_lane_pauses_itself(
        self,
    ) -> None:
        self.assertEqual(_day_action(_pair("other")), {"translate": "pause"})


if __name__ == "__main__":
    unittest.main()
