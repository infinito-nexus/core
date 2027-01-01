# covers: utils/roles/db/faults/redis.py utils/roles/db/faults/__main__.py roles/svc-db-redis/meta/services.yml roles/svc-db-redis/files/shell/faults/**
from __future__ import annotations

import base64
import tempfile
import unittest
import unittest.mock as mock
from types import SimpleNamespace
from typing import Any

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.kubernetes.model import SERVICE_LABEL
from utils.roles.db.faults import __main__ as program
from utils.roles.db.faults.__main__ import ENGINES, scripts_of
from utils.roles.db.faults.cluster import RoundError
from utils.roles.db.faults.redis import RedisCluster
from utils.roles.db.faults.setting import FAULTS, LOSS
from utils.roles.db.redis_cluster import CONFIG, SECRETS
from utils.roles.mapping import ROLE_FILE_META_SERVICES

WRITES = "role:master\r\nmin_slaves_good_slaves:2\r\n"
ALONE = "role:master\r\nmin_slaves_good_slaves:0\r\n"
COPIES = "role:slave\r\n"


def _pod(name: str, node: str, **more: str) -> dict[str, Any]:
    marks = {SERVICE_LABEL: "redis"}
    return {
        "metadata": {"name": name, "labels": marks, **more},
        "spec": {"nodeName": node},
    }


class TestRedisCluster(unittest.TestCase):
    def setUp(self) -> None:
        self.cluster = RedisCluster(
            "kubectl", {"s1": "one"}, "svc-db-redis", "redis", "redis"
        )
        self.pods = [_pod(f"redis-{number}", f"s{number}") for number in range(3)]

    def _with(self, *said: str) -> Any:
        """
        Args:
            said: what each instance answers, or nothing for one that is silent.
        """

        def ask(pod: str, _database: str, _statement: str) -> str:
            answer = said[int(pod[-1])]
            if not answer:
                raise RoundError("no answer")
            return answer

        return mock.patch.multiple(
            self.cluster,
            own=mock.Mock(return_value={"items": self.pods}),
            ask_instance=mock.Mock(side_effect=ask),
        )

    def test_the_middle_one_of_the_confirmed_writes_is_deleted_at_the_writer(
        self,
    ) -> None:
        run = SimpleNamespace(run_id="round-1-writer", acks={7: 0, 3: 0, 5: 0})
        with (
            mock.patch.object(self.cluster, "writer", return_value=("redis-1", "s1")),
            mock.patch.object(self.cluster, "ask_instance") as asked,
        ):
            self.assertEqual(5, self.cluster.drop_write("4", run))
        asked.assert_called_once_with("redis-1", "4", "DEL failover:round-1-writer:5")

    def test_the_writer_is_the_one_a_replica_answers(self) -> None:
        with self._with(ALONE, WRITES, COPIES):
            self.assertEqual(("redis-1", "s1"), self.cluster.writer())
            self.assertEqual(
                {"redis-0": "s0", "redis-2": "s2"}, self.cluster.replicas()
            )

    def test_an_instance_on_a_lost_server_is_not_asked(self) -> None:
        self.cluster.lost.add("s0")
        with self._with(WRITES, "", WRITES):
            self.assertEqual(("redis-2", "s2"), self.cluster.writer())

    def test_no_writer_is_an_error(self) -> None:
        with self._with(COPIES, ALONE, ""), self.assertRaises(RoundError):
            self.cluster.writer()

    def test_an_instance_that_ends_does_not_count(self) -> None:
        self.pods[1]["metadata"]["deletionTimestamp"] = "now"
        with self._with(COPIES, WRITES, COPIES):
            self.assertNotIn("redis-1", self.cluster.instances())

    def test_the_clients_sign_in_as_the_apps_do(self) -> None:
        text = "dir /data\nuser default on >hunter-word ~* +@all\nuser x on >other +a\n"
        volume = {"name": SECRETS, "secret": {"secretName": "secrets-1"}}
        spec = {"template": {"spec": {"volumes": [{"name": "scripts"}, volume]}}}
        secret = {"data": {CONFIG: base64.b64encode(text.encode()).decode()}}
        with (
            mock.patch.object(self.cluster, "state", return_value={"spec": spec}),
            mock.patch.object(self.cluster, "own", return_value=secret),
        ):
            self.assertEqual("hunter-word", self.cluster.login("web-app-a")["password"])

    def test_every_instance_has_to_run_the_newest_settings(self) -> None:
        for name, status, gaps in (
            ("whole", {"readyReplicas": 3, "updatedReplicas": 3}, 0),
            ("one missing", {"readyReplicas": 2, "updatedReplicas": 3}, 1),
            ("one older", {"readyReplicas": 3, "updatedReplicas": 2}, 1),
            ("none", {}, 1),
        ):
            state = {
                "metadata": {"generation": 1},
                "spec": {"replicas": 3},
                "status": {"observedGeneration": 1, **status},
            }
            with (
                self.subTest(name),
                mock.patch.object(self.cluster, "state", return_value=state),
            ):
                self.assertEqual(gaps, len(self.cluster.engine_gaps()))


class TestEngines(unittest.TestCase):
    def test_the_clients_of_each_engine_find_their_programs(self) -> None:
        for name, engine in ENGINES.items():
            with self.subTest(name):
                scripts = scripts_of(engine)
                self.assertLessEqual({"writer.sh", "held.sh", "session.sh"}, {*scripts})
                folder = PROJECT_ROOT / "roles" / engine.role
                self.assertTrue((folder / engine.programs / engine.sessions).is_file())

    def test_a_round_of_each_engine_gets_its_port_and_its_image(self) -> None:
        for name, engine in ENGINES.items():
            meta = load_yaml(
                PROJECT_ROOT / "roles" / engine.role / ROLE_FILE_META_SERVICES
            )[name]
            pod = {"containers": [{"name": name, "image": "registry/built:1-abc"}]}
            state = {"spec": {"template": {"spec": pod}}}
            with (
                self.subTest(name),
                tempfile.TemporaryDirectory() as folder,
                mock.patch.object(engine.cluster, "state", return_value=state),
                mock.patch.object(program, "failed", return_value=False),
                mock.patch.object(program, "Round") as one,
            ):
                one.return_value.run.return_value = {}
                words = {
                    "engine": name,
                    "fault": "dead",
                    "rounds": 1,
                    "results": f"{folder}/results",
                    "records": folder,
                    "access": "s1=file",
                    "fault-command": "lab",
                    "application": "web-app-a",
                }
                self.assertEqual(
                    0, program.main([f"--{key}={word}" for key, word in words.items()])
                )
                setting = one.call_args.args[1]
                self.assertIn(setting.port, meta["ports"]["internal"].values())
                own = meta["cluster"].get("image")
                self.assertEqual(
                    f"{own}:{meta['cluster']['tag']}"
                    if own
                    else "registry/built:1-abc",
                    setting.image,
                )

    def test_every_engine_names_a_target_for_every_fault(self) -> None:
        for name, engine in ENGINES.items():
            folder = PROJECT_ROOT / "roles" / engine.role
            meta = load_yaml(folder / ROLE_FILE_META_SERVICES)[name]
            with self.subTest(name):
                self.assertEqual({*FAULTS}, {*meta["cluster"]["targets"], LOSS})

    def test_a_round_that_an_engine_cannot_run_is_refused_before_it_starts(
        self,
    ) -> None:
        given = ["--results=r", "--records=r", "--access=s1=file", "--rounds=1"]
        given += ["--fault-command=lab", "--application=web-app-a"]
        with (
            mock.patch.object(program, "Round") as one,
            self.assertRaisesRegex(SystemExit, "no way to hold a replica back"),
        ):
            program.main([*given, "--engine=redis", "--fault=pod", "--behind"])
        one.assert_not_called()


if __name__ == "__main__":
    unittest.main()
