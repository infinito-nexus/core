# covers: roles/svc-db-redis/files/shell/kubernetes/leave.sh roles/svc-db-redis/files/shell/kubernetes/common.sh
"""What a writer that ends asks for while the Sentinels are slow."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from ._cluster import ADDRESSES, SCRIPTS

OWN = ADDRESSES[0]
STAND_IN = Path(__file__).parent / "fixtures/keeper/cli.sh"
STATE = (
    "role:master\r\nmaster_repl_offset:7\r\n"
    "slave0:ip={address},port=6379,state=online,offset=7,lag=0\r\n"
)


class TestLeaveHoldsWrites(unittest.TestCase):
    def asked(self, replica: str) -> str:
        """
        Args:
            replica: the address of the replica that has every write.

        Returns:
            What the writer asked for until it ended, in this order.
        """
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            programs = folder / "bin"
            programs.mkdir()
            shutil.copy2(STAND_IN, programs / "redis-cli")
            (folder / "password").write_text("a")
            (folder / f"{OWN}.info").write_text(STATE.format(address=replica))
            for address in ADDRESSES:
                (folder / f"{address}.sentinel").write_text(
                    f"name\nredis\nconfig-epoch\n5\n{OWN}\n6379\n"
                )
            subprocess.run(
                ["/bin/sh", str(SCRIPTS / "leave.sh")],
                env={
                    "PATH": f"{programs}:{os.environ['PATH']}",
                    "ANSWERS": str(folder),
                    "SCRIPTS": str(SCRIPTS),
                    "INSTANCES": " ".join(ADDRESSES),
                    "ORDINAL": "0",
                    "OWN_ADDRESS": OWN,
                    "REDIS_PORT": "6379",
                    "SENTINEL_PORT": "26379",
                    "MASTER_NAME": "redis",
                    "SENTINEL_USER": "sentinel",
                    "PASSWORD_FILE": str(folder / "password"),
                    "ANSWER_SECONDS": "5",
                    "LEAVE_SECONDS": "3",
                    "LEAVE_TRIES": "5",
                    "PAUSE_MS": "5000",
                },
                check=True,
                timeout=30,
            )
            return (folder / "asked").read_text()  # nocheck: cache-read  it grows

    def test_no_write_is_taken_until_another_one_is_named(self) -> None:
        for replica in ("10.0.0.2", "fd00::2"):
            with self.subTest(replica=replica):
                _before, _given, after = self.asked(replica).partition(
                    "SENTINEL FAILOVER"
                )
                self.assertIn("SENTINEL MASTER", after)
                self.assertIn(f"{OWN} CLIENT PAUSE 5000 WRITE", after)


if __name__ == "__main__":
    unittest.main()
