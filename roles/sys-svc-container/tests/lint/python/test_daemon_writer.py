from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT

_DAEMON_CONFIG = (
    PROJECT_ROOT / "roles" / "sys-svc-container" / "tasks" / "daemon_config.yml"
)
_GUARD = "🛑 Refuse a daemon key dockerd already gets as a flag"
_WRITE = "🔧 Configure the container daemon"


class TestDaemonWriter(unittest.TestCase):
    def test_the_guard_runs_before_the_write(self):
        tasks = DataLoader().load_from_file(str(_DAEMON_CONFIG)) or []
        names = [task.get("name") for task in tasks]
        self.assertLess(names.index(_GUARD), names.index(_WRITE))


if __name__ == "__main__":
    unittest.main()
