# covers: roles/svc-db-redis/files/shell/faults/ask.sh roles/svc-db-redis/tests/integration/python/files/faults/fixtures/**
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

PROGRAM = PROJECT_ROOT / "roles/svc-db-redis/files/shell/faults/ask.sh"
STAND_IN = Path(__file__).parent / "fixtures"
SETTINGS = """port 6379
user sentinel on >of-the-sentinel allchannels
user default on >of-the-apps ~* +@all
"""


class TestAsk(unittest.TestCase):
    def test_the_commands_reach_the_instance_with_the_login_of_the_apps(self) -> None:
        commands = "SET a 1\nWAIT 1 100"
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder, "redis.conf")
            settings.write_text(SETTINGS)
            done = subprocess.run(
                ["/bin/sh", str(PROGRAM), commands],
                env={
                    "PATH": f"{STAND_IN}:/usr/bin:/bin",
                    "REDIS_CONF": str(settings),
                    "OWN_ADDRESS": "10.0.0.1",
                    "REDIS_PORT": "6379",
                },
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
            )
        login, call, given = done.stdout.split("\n", 2)
        self.assertEqual("of-the-apps", login)
        self.assertEqual("-h 10.0.0.1 -p 6379 --raw", call)
        self.assertEqual(f"{commands}\n", given)
        self.assertNotIn(login, done.stderr)


if __name__ == "__main__":
    unittest.main()
