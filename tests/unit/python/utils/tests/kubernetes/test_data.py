# covers: utils/tests/kubernetes/data.py utils/roles/db/faults/__main__.py roles/svc-db-mariadb/meta/services.yml roles/svc-db-openldap/meta/services.yml roles/svc-db-postgres/meta/services.yml roles/svc-db-redis/meta/services.yml
from __future__ import annotations

import json
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.db.faults.__main__ import ENGINES, parse_args
from utils.roles.db.faults.setting import LOSS
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.tests.kubernetes import data

ENGINE = "svc-db-mariadb"
SERVERS = ["t-swarm-mgr-01", "t-swarm-mgr-02", "t-swarm-mgr-03"]
ENV = {
    "INFINITO_DEPLOY_MODE": "kubernetes",
    "SWARM_LAB_MANAGERS": " ".join(SERVERS),
}


def _pod(server: str, kind: str = "StatefulSet") -> dict:
    return {
        "metadata": {"ownerReferences": [{"kind": kind}]},
        "spec": {"nodeName": server},
    }


class TestData(unittest.TestCase):
    def _run(
        self, part: str, codes: dict[str, int | list[int]], app_id: str = ENGINE
    ) -> tuple[int, list[tuple]]:
        """
        Args:
            part: the part of the test.
            codes: the exit status of each step that fails, by its label, or one
                for each time it is tried.
            app_id: the role of the engine.

        Returns:
            The exit status of the run, and label, call and environment of its steps.
        """
        seen = []

        def step(cmd: list[str], *, env: dict[str, str], label: str) -> int:
            seen.append((label, cmd, env))
            code = codes.get(label, 0)
            return code.pop(0) if isinstance(code, list) else code

        owner = "Cluster" if app_id == data.CLOUDNATIVEPG else "StatefulSet"
        found = [_pod(SERVERS[0], owner), _pod(SERVERS[2], owner)]
        pods = {"items": [*found, _pod("a", "DaemonSet")]}
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.dict(data.os.environ, {**ENV, "APP_ID": app_id}),
            mock.patch.object(data, "run_step", side_effect=step),
            mock.patch.object(data.subprocess, "run") as asked,
            mock.patch.object(data, "time") as clock,
        ):
            asked.return_value.stdout = json.dumps(pods)
            clock.monotonic.side_effect = lambda: sum(
                wait.args[0] for wait in clock.sleep.call_args_list
            )
            rc = data.main(["--part", part, "--results", folder])
        return rc, seen

    def test_together_the_parts_cause_every_fault_with_a_target(self) -> None:
        for app_id, app in data.APPS.items():
            with self.subTest(app_id):
                role = PROJECT_ROOT / "roles" / app_id
                name = entity_name(app_id)
                meta = load_yaml_any(str(role / ROLE_FILE_META_SERVICES))[name]
                caused = set()
                for part in data.ROUNDS:
                    for _label, call, env in self._run(part, {}, app_id)[1]:
                        self.assertEqual(app, env["SWARM_LAB_CONSUMER"])
                        if "utils.roles.db.faults" in call:
                            asked = parse_args(call[3:])
                            self.assertEqual(
                                (name, app), (asked.engine, asked.application)
                            )
                            self.assertEqual(
                                [f"{one}={one}" for one in SERVERS], asked.access
                            )
                            self.assertTrue(
                                Path(asked.change_command.split()[0]).is_file()
                            )
                            caused |= set(asked.fault)
                self.assertEqual({*meta["cluster"]["targets"], LOSS}, caused)

    def test_a_replica_falls_behind_where_the_role_can_hold_it_back(self) -> None:
        for app_id in data.APPS:
            with self.subTest(app_id):
                calls = [
                    call for _label, call, _env in self._run("instances", {}, app_id)[1]
                ]
                self.assertEqual(
                    ENGINES[entity_name(app_id)].behind.is_file(),
                    any(data.BEHIND in call for call in calls),
                )

    def test_a_broken_promise_fails_the_run_and_the_others_are_still_tried(
        self,
    ) -> None:
        plan = [label for label, *_ in self._run("instances", {})[1]]
        rc, seen = self._run("instances", {plan[1]: 1})
        self.assertEqual((1, plan), (rc, [label for label, *_ in seen]))

    def test_nothing_is_tried_after_a_failed_deploy(self) -> None:
        for part in (*data.ROUNDS, data.RESTORE):
            with self.subTest(part):
                rc, seen = self._run(part, {"deploy": 4})
                self.assertEqual((4, 1), (rc, len(seen)))

    def test_a_server_is_lost_for_good_that_holds_an_instance(self) -> None:
        for app_id in data.APPS:
            with self.subTest(app_id):
                rc, seen = self._run(data.SERVERS, {}, app_id)
                lost = [call[-1] for _label, call, _env in seen if call[-2] == "kill"]
                self.assertEqual((0, [SERVERS[2]]), (rc, lost))
                rc, seen = self._run(data.SERVERS, {"forget it": 2}, app_id)
                self.assertEqual((1, "forget it"), (rc, seen[-1][0]))

    def test_a_server_is_forgotten_once_the_writer_has_moved(self) -> None:
        plan = [label for label, *_ in self._run(data.SERVERS, {})[1]]
        answers = [2, 2, 0]
        rc, seen = self._run(data.SERVERS, {data.FORGET: answers})
        self.assertFalse(rc)
        self.assertFalse(answers)
        self.assertEqual(plan, list(dict.fromkeys(label for label, *_ in seen)))

    def test_an_engine_without_steps_for_a_restore_deploys_nothing(self) -> None:
        for app_id in sorted({*data.APPS} - {*data.RESTORED}):
            with self.subTest(app_id), self.assertRaises(SystemExit):
                self._run(data.RESTORE, {}, app_id)

    def test_the_restore_runs_with_the_backup_and_the_app_of_the_engine(self) -> None:
        _rc, seen = self._run(data.RESTORE, {})
        env = seen[0][2]
        self.assertEqual(
            (data.BACKUP_APP, data.APPS[ENGINE]),
            (env["APP_ID"], env["SWARM_LAB_CONSUMER"]),
        )


if __name__ == "__main__":
    unittest.main()
