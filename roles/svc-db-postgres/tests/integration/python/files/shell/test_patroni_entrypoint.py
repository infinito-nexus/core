"""An empty instance founds a cluster only when the store answers and nobody runs a database."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

ENTRYPOINT = PROJECT_ROOT / "roles/svc-db-postgres/files/shell/patroni-entrypoint.sh"
IMAGE = Path(__file__).with_name("fixtures") / "patroni_image.sh"
TOOLS = (
    *("chown", "gosu", "hostname", "install"),
    *("patroni", "patronictl", "pg_isready", "sleep"),
)
GRACE = "17"
CLONES = "store 7301"


def _start(
    store: tuple[str, ...],
    *,
    founder: bool,
    running: tuple[str, ...] = (),
    data: bool = False,
) -> list[str]:
    """Start one instance with every tool of the image replaced.

    Args:
        store: what the coordination store says, one entry per question.
        founder: whether the deploy lets this instance found a cluster.
        running: the other instances whose database answers.
        data: whether the volume of this instance holds a database.

    Returns:
        The steps of the instance in their order; ``start`` hands over to Patroni.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "bin").mkdir()
        for tool in TOOLS:
            (root / "bin" / tool).symlink_to(IMAGE)
        (root / "store").write_text("\n".join((*store, "")), encoding="utf-8")
        (root / "running").write_text("\n".join((*running, "")), encoding="utf-8")
        (root / "calls").write_text("", encoding="utf-8")
        pgdata = root / "volume" / "docker"
        pgdata.mkdir(parents=True)
        if data:
            (pgdata / "PG_VERSION").write_text("19\n", encoding="utf-8")
        subprocess.run(
            [
                "sh",
                str(ENTRYPOINT),
                str(root / "secret.yml"),
                str(root / "patroni.yml"),
            ],
            env={
                **os.environ,
                "PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "STUB_ROOT": str(root),
                "PGDATA": str(pgdata),
                "DB_REPLICATION_SUBNET": "10.0.0.0/24",
                "DB_POSTGRES_PORT": "5432",
                "DB_PATRONI_API_PORT": "8008",
                "DB_BOOTSTRAP_ALLOWED": str(founder).lower(),
                "DB_BOOTSTRAP_GRACE": GRACE,
                "DB_PEERS": "postgres-mgr-02 postgres-mgr-03",
                "DB_OS_USER": "postgres",
                "DB_OS_GID": "999",
            },
            capture_output=True,
            timeout=60,
            check=True,
        )
        return read_text(str(root / "calls")).splitlines()


class TestPatroniEntrypoint(unittest.TestCase):
    def test_the_grace_starts_when_the_store_answers(self) -> None:
        self.assertEqual(
            _start(("down", "down", "uninitialized"), founder=True)[-3:],
            ["store uninitialized", f"sleep {GRACE}", "start"],
        )

    def test_a_founder_that_lost_its_disk_clones_the_running_database(self) -> None:
        steps = _start(
            ("uninitialized", "uninitialized", "7301"),
            founder=True,
            running=("postgres-mgr-03",),
        )
        self.assertEqual([CLONES, "start"], steps[-2:])

    def test_another_empty_instance_never_founds(self) -> None:
        steps = _start(("down", "uninitialized", "7301"), founder=False)
        self.assertEqual([CLONES, "start"], steps[-2:])
        self.assertNotIn(f"sleep {GRACE}", steps)

    def test_an_instance_with_a_database_starts_at_once(self) -> None:
        self.assertEqual(["start"], _start(("down",), founder=True, data=True))


if __name__ == "__main__":
    unittest.main()
