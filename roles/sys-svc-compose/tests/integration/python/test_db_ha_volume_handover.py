# covers: roles/svc-db-*/** roles/svc-dcs-etcd/**
"""Two servers never have the data volume of one engine open, whichever form follows the other."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils import PROJECT_ROOT

HOSTS = ("mgr-01", "mgr-02", "mgr-03")
SWARM = Path(__file__).with_name("fixtures") / "swarm_services.sh"
TASKS = PROJECT_ROOT / "roles" / "sys-svc-compose" / "tasks" / "utils"
HANDOVER = TASKS / "db" / "ha" / "volume_handover.yml"
RESUME = TASKS / "db" / "ha" / "resume_standalone.yml"


def _run(
    tasks: Path,
    engine: str,
    listed: tuple[str, ...],
    services: dict[str, int],
    slow: int = 0,
    **facts,
) -> dict[str, Any]:
    """Run one shared step for one engine against a stand-in swarm, the handover as a handler.

    Args:
        tasks: task file to run.
        engine: engine role.
        listed: hosts in the group of the engine.
        services: swarm service name to its replicas.
        slow: questions about tasks that still find the stopped server running.
        facts: variables the caller of the task file sets.

    Returns:
        The run, with every change and every answer about tasks in ``calls``.
    """
    as_handler = tasks == HANDOVER
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        (base / "slow").write_text(str(slow), encoding="utf-8")
        (base / "roles").symlink_to(PROJECT_ROOT / "roles")
        (base / "services").mkdir()
        for name, replicas in services.items():
            (base / "services" / name).write_text(str(replicas), encoding="utf-8")
        step = {"name": "step", "ansible.builtin.include_tasks": str(tasks)}
        change = {
            "ansible.builtin.debug": {"msg": "changed"},
            "changed_when": True,
            "notify": step["name"],
        }
        nodes = {host: {"ansible_connection": "local"} for host in HOSTS}
        return play_with_fake_container(
            base,
            SWARM,
            [change if as_handler else step],
            {
                "application_id": engine,
                "DEPLOYMENT_MODE": "swarm",
                "IS_SWARM_MODE": True,
                "STACK_HOST": HOSTS[0],
                "ansible_become": False,
                **facts,
            },
            {
                "all": {
                    "children": {
                        "svc-swarm-node": {"hosts": nodes},
                        engine: {"hosts": {host: {} for host in listed}},
                    }
                }
            },
            handlers=[step] if as_handler else [],
        )


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestVolumeHandover(unittest.TestCase):
    def _calls(self, engine, listed, services, *, migrating, slow=0) -> list[str]:
        run = _run(
            HANDOVER,
            engine,
            listed,
            services,
            slow,
            DB_HA_MIGRATING={engine: migrating},
        )
        self.assertEqual(0, run["rc"], run["output"])
        return [" ".join(call) for call in run["calls"]]

    def test_a_migration_waits_until_the_standalone_server_is_gone(self) -> None:
        services = {"redis_redis": 1, "web_app": 1}
        self.assertEqual(
            self._calls("svc-db-redis", HOSTS, services, migrating=True, slow=2),
            ["scale redis_redis=0", "tasks running", "tasks running", "tasks gone"],
        )

    def test_the_way_back_stops_every_instance_and_its_sidecar(self) -> None:
        services = {
            "redis_redis": 2,
            "redis_redis-mgr-01": 1,
            "redis_redis-sentinel-mgr-01": 1,
        }
        self.assertEqual(
            self._calls("svc-db-redis", HOSTS[:1], services, migrating=False, slow=1),
            [
                "scale redis_redis-mgr-01=0",
                "scale redis_redis-sentinel-mgr-01=0",
                "tasks running",
                "tasks gone",
            ],
        )

    def test_a_running_cluster_is_left_alone(self) -> None:
        services = {"mariadb_mariadb": 2, "mariadb_mariadb-mgr-01": 1}
        self.assertEqual(
            self._calls("svc-db-mariadb", HOSTS, services, migrating=False), []
        )

    def test_a_standalone_server_that_stays_standalone_is_left_alone(self) -> None:
        self.assertEqual(
            self._calls(
                "svc-db-postgres", HOSTS[:1], {"postgres_postgres": 1}, migrating=False
            ),
            [],
        )


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestResumeStandalone(unittest.TestCase):
    def _resume(
        self, services: dict[str, int], migrating: bool = True
    ) -> dict[str, Any]:
        return _run(
            RESUME,
            "svc-db-mariadb",
            HOSTS,
            services,
            _db_ha_prepare_service="mariadb_mariadb",
            DB_HA_MIGRATING={"svc-db-mariadb": migrating},
        )

    def test_an_engine_that_does_not_migrate_is_left_alone(self) -> None:
        run = self._resume({"mariadb_mariadb": 0}, migrating=False)
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual([], run["calls"])

    def test_a_server_that_an_earlier_attempt_stopped_runs_again(self) -> None:
        run = self._resume({"mariadb_mariadb": 0})
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual([["scale", "mariadb_mariadb=1"]], run["calls"])

    def test_a_running_server_is_left_alone(self) -> None:
        run = self._resume({"mariadb_mariadb": 1})
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual([], run["calls"])

    def test_no_second_server_starts_beside_an_instance_on_the_volume(self) -> None:
        run = self._resume({"mariadb_mariadb": 0, "mariadb_mariadb-mgr-01": 1})
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("already started mariadb_mariadb-mgr-01,", run["output"])
        self.assertEqual([], run["calls"])


if __name__ == "__main__":
    unittest.main()
