# covers: group_vars/all/07_schedule.yml
from __future__ import annotations

import unittest
from datetime import time, timedelta

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ORDER = (
    "SYS_SCHEDULE_BACKUP_SECRETS_TO_LOCAL",
    "SYS_SCHEDULE_BACKUP_KUBERNETES_TO_LOCAL",
    "SYS_SCHEDULE_BACKUP_LOCAL_TO_DEVICE",
)


class TestBackupScheduleOrder(unittest.TestCase):
    def test_each_backup_starts_after_the_latest_start_of_the_one_before(self) -> None:
        schedule = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/07_schedule.yml"))
        starts = [
            time.fromisoformat(schedule[name].removeprefix("*-*-* ")) for name in ORDER
        ]
        secrets, cluster, device = (
            timedelta(hours=start.hour, minutes=start.minute) for start in starts
        )
        delay = timedelta(minutes=int(schedule["RANDOMIZED_DELAY_SEC"].rstrip("min")))
        self.assertGreater(cluster, secrets + delay)
        self.assertGreater(device, cluster + delay)


if __name__ == "__main__":
    unittest.main()
