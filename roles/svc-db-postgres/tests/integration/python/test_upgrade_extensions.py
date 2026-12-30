from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

from tests.utils.role.play import PLAYBOOK, play_with_fake_container

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-db-postgres"
RUN = {"ansible.builtin.include_tasks": str(ROLE / "tasks" / "upgrade" / "run.yml")}
FAKE_CONTAINER = Path(__file__).parent / "fixtures" / "upgrade_container.sh"
CONTRIB = ("plpgsql", "uuid-ossp")
RUNNING = "postgres-client fedcba987654\npostgres 0123456789ab\n"
STOPPED = ""


def _write_answers(
    base: Path,
    databases: dict[str, tuple[str, ...]],
    shipped: tuple[str, ...],
    running: str,
) -> None:
    """Args:
    base: the directory the stand-in reads its answers from.
    databases: database name to the extensions installed in it.
    shipped: the extensions the upgrade image holds for the new major.
    running: name and id of every running container that uses the volume.
    """
    (base / "running").write_text(running, encoding="utf-8")
    (base / "extensions").mkdir()
    for name, extensions in databases.items():
        (base / "extensions" / name).write_text(
            "".join(f"{extension}\n" for extension in extensions), encoding="utf-8"
        )
    (base / "controls").write_text(
        "".join(
            f"/usr/share/postgresql/19/extension/{extension}.control\n"
            for extension in shipped
        ),
        encoding="utf-8",
    )


def _variables(cluster: Path) -> dict[str, Any]:
    """Args:
        cluster: the directory of the old cluster.

    Returns:
        The variables the upgrade tasks read.
    """
    return {
        "application_id": "svc-db-postgres",
        "entity_name": "postgres",
        "STACK_HOST": "localhost",
        "IS_STACK_HOST": True,
        "IS_COMPOSE_MODE": True,
        "IS_SWARM_MODE": False,
        "POSTGRES_CONTAINER": "postgres",
        "POSTGRES_IMAGE": "postgres",
        "POSTGRES_VERSION": "19",
        "POSTGRES_VERSION_MAJOR": "19",
        "POSTGRES_VOLUME": "postgres_data",
        "POSTGRES_VOLUME_TARGET": "/var/lib/postgresql",
        "POSTGRES_UPGRADE_IMAGE": "postgres-upgrade",
        "POSTGRES_UPGRADE_BACKUP_CONFIRMED": True,
        "POSTGRES_UPGRADE_STOP_SECONDS": 600,
        "POSTGRES_LIBRARIES": [],
        "POSTGRES_OS_USER": "postgres",
        "POSTGRES_OS_UID": 999,
        "POSTGRES_OS_GID": 999,
        "postgres_cluster": {
            "root": str(cluster.parent.parent),
            "source": "18/docker",
            "source_path": str(cluster),
            "major": 18,
            "majors": [18, 19],
        },
    }


def _run(
    base: Path,
    databases: dict[str, tuple[str, ...]],
    shipped: tuple[str, ...],
    running: str,
) -> dict[str, Any]:
    """Args:
        base: an empty directory for this run.
        databases: see ``_write_answers``.
        shipped: see ``_write_answers``.
        running: see ``_write_answers``.

    Returns:
        The run and the ``verbs`` of its container calls in their order.
    """
    _write_answers(base, databases, shipped, running)
    cluster = base / "volume" / "_data" / "18" / "docker"
    cluster.mkdir(parents=True)
    (cluster / "PG_VERSION").write_text("18\n", encoding="utf-8")
    (base / "files").symlink_to(ROLE / "files")
    run = play_with_fake_container(base, FAKE_CONTAINER, [RUN], _variables(cluster))
    return {**run, "verbs": [call[0] for call in run["calls"]]}


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestExtensionsAreCheckedWhileTheOldServerRuns(unittest.TestCase):
    runs: ClassVar[dict[str, dict[str, Any]]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        covered = {"postgres": ("plpgsql",), "forum": ("plpgsql", "vector")}
        leftover = {**covered, "maps": ("plpgsql", "postgis", "uuid-ossp")}
        with tempfile.TemporaryDirectory() as tmp:
            for name, scenario in {
                "covered": (covered, (*CONTRIB, "vector"), RUNNING),
                "leftover": (leftover, CONTRIB, RUNNING),
                "stopped": ({}, CONTRIB, STOPPED),
            }.items():
                base = Path(tmp) / name
                base.mkdir()
                cls.runs[name] = _run(base, *scenario)

    def test_an_extension_without_a_package_stops_before_the_server_does(self) -> None:
        run = self.runs["leftover"]
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertNotIn("stop", run["verbs"])
        self.assertNotIn("rm", run["verbs"])

    def test_the_stop_names_every_database_and_its_extension(self) -> None:
        output = self.runs["leftover"]["output"]
        self.assertIn("Database forum uses vector,", output)
        self.assertIn("Database maps uses postgis,", output)
        self.assertNotIn("Database postgres uses", output)

    def test_covered_extensions_let_the_upgrade_run(self) -> None:
        run = self.runs["covered"]
        self.assertEqual(0, run["rc"], run["output"])
        self.assertLess(run["verbs"].index("exec"), run["verbs"].index("stop"))

    def test_a_stopped_server_does_not_block_the_upgrade(self) -> None:
        run = self.runs["stopped"]
        self.assertEqual(0, run["rc"], run["output"])
        self.assertNotIn("exec", run["verbs"])
        self.assertIn("stop", run["verbs"])


if __name__ == "__main__":
    unittest.main()
