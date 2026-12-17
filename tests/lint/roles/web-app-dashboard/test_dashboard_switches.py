from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

APP = "web-app-dashboard"
ROLE = PROJECT_ROOT / "roles" / APP
SERVICES = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
SCHEDULE = load_yaml_any(str(PROJECT_ROOT / "group_vars" / "all" / "07_schedule.yml"))


class TestStatusTiming(unittest.TestCase):
    def test_the_staleness_threshold_bridges_the_nightly_sweep_pause(self):
        first, last = (
            int(hour)
            for hour in re.fullmatch(
                r"(\d+)\.\.(\d+)", SCHEDULE["HOURS_SERVER_AWAKE"]
            ).groups()
        )
        nightly_gap = (24 - last + first) * 3600
        stale = SERVICES["dashboard"]["status"]["stale_after_seconds"]

        self.assertIn(
            "{{ HOURS_SERVER_AWAKE }}:00:00", SCHEDULE["SYS_SCHEDULE_HEALTH_NGINX"]
        )
        self.assertGreater(stale, nightly_gap)

    def test_the_poll_is_shorter_than_the_hourly_sweep(self):
        poll = SERVICES["dashboard"]["status"]["poll_seconds"]
        minute, second = re.fullmatch(
            r"\*-\*-\* \{\{ HOURS_SERVER_AWAKE \}\}:(\d+):(\d+)",
            SCHEDULE["SYS_SCHEDULE_HEALTH_NGINX"],
        ).groups()
        self.assertEqual((int(minute), int(second)), (0, 0))
        sweep = 60 * 60

        self.assertGreater(poll, 0)
        self.assertLess(poll, sweep)


if __name__ == "__main__":
    unittest.main()
