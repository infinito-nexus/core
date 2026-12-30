"""After the coordination store was rebuilt the instance with the newest data leads."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

FIXTURE = Path(__file__).parent / "fixtures" / "patroni_container.sh"
ROLE = PROJECT_ROOT / "roles/svc-db-postgres"
HOSTS = ("mgr-01", "mgr-02", "mgr-03")


def _position(timeline: int, writes: bool, position: int) -> str:
    return f"{timeline:010d} {int(writes)} {position:020d}\n"


ALL = "{{ lookup('db_instances', 'svc-db-postgres').instances }}"
NEWEST_LAST = {
    "mgr-01": _position(4, False, 900),
    "mgr-02": _position(4, False, 1000),
    "mgr-03": _position(4, True, 1000),
}

ONE_ANSWERS = {"mgr-01": _position(4, False, 900)}


def _run(
    tasks_from: str,
    answers: dict[str, str],
    keys: str | None = "",
    data: tuple[str, ...] = HOSTS,
    running: tuple[str, ...] = HOSTS,
    shut_out: tuple[str, ...] = (),
    **params: str,
) -> dict[str, Any]:
    """Run one task file of the role against three instances.

    Args:
        tasks_from: task file of the role.
        answers: host id to what its instance says about its data; a missing one is silent.
        keys: what the coordination store holds; None when no member of it answers.
        data: hosts whose volume holds data.
        running: hosts whose instance is a service of the swarm.
        shut_out: hosts whose instance cannot log in to the coordination store.
        params: parameters of the task file.

    Returns:
        The run, with the restarted instances in ``restarted`` and the one
        the deploy has to move first in ``lead``.
    """
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        (base / "positions").mkdir()
        for host, answer in answers.items():
            (base / "positions" / f"postgres-{host}").write_text(
                answer, encoding="utf-8"
            )
        (base / "services").write_text(
            "".join(f"postgres_postgres-{host}\n" for host in running), encoding="utf-8"
        )
        (base / "shut_out").write_text(
            "".join(f"postgres-{host}\n" for host in shut_out), encoding="utf-8"
        )
        if keys is not None:
            (base / "keys").write_text(keys, encoding="utf-8")
        nodes = {host: {"ansible_connection": "local"} for host in HOSTS}
        listed = {"hosts": {host: {} for host in HOSTS}}
        run = play_with_fake_container(
            base,
            FIXTURE,
            [
                {
                    "ansible.builtin.include_role": {
                        "name": "svc-db-postgres",
                        "tasks_from": tasks_from,
                    },
                    "vars": params,
                },
                {
                    "ansible.builtin.copy": {
                        "content": "{{ DB_HA_ROLL_LEAD['svc-db-postgres'] | default('') }}",
                        "dest": str(base / "lead"),
                        "mode": "0600",
                    }
                },
            ],
            {
                "BIN_RESOLVE_CONTAINER_ID": "echo",
                "DB_HA_VOLUMES_WITH_DATA": {
                    host: [f"postgres_data_{host}"] if host in data else []
                    for host in HOSTS
                },
                "DEPLOYMENT_MODE": "swarm",
                "DIR_BIN": str(base / "bin"),
                "DIR_COMPOSITIONS": f"{base}/compositions/",
                "ETCD_ROOT_PASSWORD": "root-of-the-stand-in",
                "IS_SWARM_MODE": True,
                "MASK_CREDENTIALS_IN_LOGS": False,
                "POSTGRES_DELAY": 0,
                "STACK_HOST": HOSTS[0],
                "ansible_become": False,
            },
            {
                "all": {
                    "vars": {"DB_HA_ROLL_LEAD": {}},
                    "children": {
                        "svc-swarm-node": {"hosts": nodes},
                        "svc-swarm-manager": listed,
                        "svc-db-postgres": listed,
                    },
                }
            },
        )
        lead = base / "lead"
        answer = read_text(str(lead)) if lead.is_file() else None
    return {
        **run,
        "restarted": [call[1] for call in run["calls"]],
        "lead": answer,
    }


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestDcsRejoin(unittest.TestCase):
    def _leader(self, answers: dict[str, str]) -> str:
        run = _run("utils/dcs/rejoin.yml", answers, dcs_instances=ALL)
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual(
            {f"postgres-{host}" for host in HOSTS}, set(run["restarted"]), run["output"]
        )
        return run["restarted"][0]

    def test_the_writer_comes_back_first(self) -> None:
        self.assertEqual("postgres-mgr-03", self._leader(NEWEST_LAST))

    def test_the_longest_history_comes_back_first_when_nobody_writes(self) -> None:
        self.assertEqual(
            "postgres-mgr-02",
            self._leader(
                {
                    "mgr-01": _position(4, False, 900),
                    "mgr-02": _position(4, False, 1000),
                    "mgr-03": _position(3, False, 5000),
                }
            ),
        )

    def test_two_silent_instances_stop_the_run_before_any_restart(self) -> None:
        run = _run("utils/dcs/rejoin.yml", ONE_ANSWERS, dcs_instances=ALL)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("2 instances do not say how far", run["output"])
        self.assertEqual([], run["restarted"])


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestBeforeTheDeployRestartsAnInstance(unittest.TestCase):
    def _restarted(self, **state: Any) -> list[str]:
        run = _run("05_ha_rotate.yml", NEWEST_LAST, **state)
        self.assertEqual(0, run["rc"], run["output"])
        return run["restarted"]

    def test_an_empty_store_gets_the_newest_data_first(self) -> None:
        self.assertEqual("postgres-mgr-03", self._restarted()[0])

    def test_a_store_that_knows_the_cluster_restarts_nobody(self) -> None:
        self.assertEqual([], self._restarted(keys="/service/postgres/leader\n"))

    def test_one_copy_leaves_nothing_to_choose(self) -> None:
        self.assertEqual([], self._restarted(data=("mgr-01",)))

    def test_instances_that_never_ran_are_not_asked(self) -> None:
        self.assertEqual([], self._restarted(running=()))

    def test_a_host_the_deploy_adds_is_not_restarted_before(self) -> None:
        old = ("mgr-01", "mgr-02")
        self.assertEqual(
            ["postgres-mgr-02", "postgres-mgr-01"],
            self._restarted(data=old, running=old),
        )

    def test_a_copy_whose_instance_is_gone_still_counts_as_silent(self) -> None:
        run = _run("05_ha_rotate.yml", ONE_ANSWERS, running=("mgr-01",))
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("2 instances do not say how far", run["output"])
        self.assertEqual([], run["restarted"])

    def test_instances_that_cannot_log_in_leave_the_first_move_to_the_deploy(self):
        run = _run("05_ha_rotate.yml", NEWEST_LAST, shut_out=HOSTS)
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual([], run["restarted"])
        self.assertEqual("postgres-mgr-03", run["lead"])

    def test_instances_that_can_log_in_leave_the_deploy_its_own_order(self) -> None:
        self.assertEqual("", _run("05_ha_rotate.yml", NEWEST_LAST)["lead"])

    def test_after_the_deploy_no_older_copy_leads_instead_of_the_newest(self) -> None:
        run = _run("03_ha_cluster.yml", NEWEST_LAST, shut_out=("mgr-03",))
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("postgres-mgr-03, which holds the newest data", run["output"])
        self.assertEqual([], run["restarted"])

    def test_a_silent_store_stops_the_deploy(self) -> None:
        run = _run("05_ha_rotate.yml", NEWEST_LAST, keys=None)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("no etcd member answered", run["output"])
        self.assertEqual([], run["restarted"])

    def test_the_store_is_asked_before_the_stack_is_deployed(self) -> None:
        tasks = [
            str(task)
            for task in load_yaml_str(read_text(str(ROLE / "tasks/00_core.yml")))
        ]
        asked = [n for n, task in enumerate(tasks) if "05_ha_rotate.yml" in task]
        deployed = [n for n, task in enumerate(tasks) if "handlers_flush" in task]
        self.assertLess(max(asked), min(deployed))


if __name__ == "__main__":
    unittest.main()
