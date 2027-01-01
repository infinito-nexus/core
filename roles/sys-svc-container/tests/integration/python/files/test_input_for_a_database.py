# covers: utils/roles/db/kubernetes.py utils/roles/db/faults/cluster.py utils/roles/db/faults/postgres.py utils/roles/db/faults/records.py roles/svc-db-postgres/tests/e2e/cli/kubernetes/ask.sh roles/svc-db-postgres/tests/e2e/cli/kubernetes/*.sql roles/sys-svc-container/files/python/container_kubernetes.py

from __future__ import annotations

import json
import os
import unittest
import unittest.mock as mock
from pathlib import Path

from utils.cache.files import read_text
from utils.roles.db.faults.cluster import RoundError
from utils.roles.db.faults.postgres import PostgresCluster
from utils.roles.db.faults.records import PROXY_QUESTIONS, Records, Sources
from utils.roles.db.kubernetes import admin_call

from ._pods import Pods, pod, service

FIXTURES = Path(__file__).parent / "fixtures"
LOSSY_EXEC = str(FIXTURES / "_lossy_exec.py")
READER = read_text(str(FIXTURES / "reader.sh"))
ROLE = "svc-db-x"
ENGINE = "postgres"
STATEMENTS = ("SELECT 1;", "INSERT INTO kept VALUES (1);\n" * 9000)
CALL = admin_call(
    {ROLE: {"services": {ENGINE: {"cluster": {"name": "main"}}}}}, ROLE, ENGINE
).split()


class TestWriter(Pods, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.answer.write_text("")
        self.program("psql", READER)
        self.services.write_text(json.dumps(service("main-rw", ROLE, engine="main")))

    def test_a_statement_arrives_whole(self) -> None:
        for statement in STATEMENTS:
            with self.subTest(size=len(statement)):
                done = self.launch(
                    *CALL, data=statement.encode(), KUBECTL_THROUGH=LOSSY_EXEC
                )
                self.assertEqual(
                    (0, True),
                    (done.returncode, done.stdout == statement.encode()),
                    done.stderr,
                )

    def test_the_pods_behind_the_service_are_looked_for(self) -> None:
        self.launch(*CALL, data=b"SELECT 1;")
        self.assertIn("pods --selector engine=main ", self.asked()[-1])
        self.assertIn(f"--namespace {ROLE} service/main-rw --", self.called()[0])

    def test_without_a_writer_it_says_what_docker_says(self) -> None:
        self.run_on(pod("main-1", "terminated"))
        done = self.launch(*CALL, data=b"SELECT 1;")
        self.assertEqual(1, done.returncode)
        self.assertIn(b"is not running", done.stderr)

    def test_a_service_without_pods_of_its_own_is_no_target(self) -> None:
        self.services.write_text(json.dumps(service("main-rw", ROLE)))
        done = self.launch(*CALL, data=b"SELECT 1;")
        self.assertEqual(1, done.returncode)
        self.assertIn(b"No such container", done.stderr)

    def test_only_a_command_reaches_pods_that_belong_to_an_operator(self) -> None:
        for call in (["restart"], ["logs"], ["inspect", "--type", "container"]):
            with self.subTest(call):
                done = self.container(*call, f"main-rw.{ROLE}.svc")
                self.assertEqual(1, done.returncode)
                self.assertIn(b"No such container", done.stderr)


class TestFaultTest(Pods, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.program("psql", READER)
        self.program("nc", READER)
        self.cluster = PostgresCluster(
            str(self.folder / "kubectl"), {"s1": "access"}, ROLE, "main", ENGINE
        )
        lossy = {
            "PATH": f"{self.folder}:{os.environ['PATH']}",
            "KUBECTL_LOG": str(self.log),
            "KUBECTL_THROUGH": LOSSY_EXEC,
        }
        patched = mock.patch.dict(os.environ, lossy)
        patched.start()
        self.addCleanup(patched.stop)

    def test_a_statement_arrives_whole(self) -> None:
        statement = "SELECT 'it''s', \"a\\b\", :'run';\nSELECT 2;"
        heard = self.cluster.administrator("app", statement, run="r1")
        self.assertEqual(statement, heard.strip())

    def test_the_questions_for_the_proxy_arrive_whole(self) -> None:
        sources = Sources(self.folder, "", "", 5432, 8405)
        records = Records(self.cluster, sources, "lab", "web-app-a", "test=r1", "r1")
        heard = records._ask_proxy("proxy-a")()
        self.assertEqual(";".join(PROXY_QUESTIONS), heard.strip())

    def test_a_replica_is_not_held_back_unseen(self) -> None:
        with self.assertRaises(RoundError):
            self.cluster.hold_back("main-2", "exit 7", 1, "app")


if __name__ == "__main__":
    unittest.main()
