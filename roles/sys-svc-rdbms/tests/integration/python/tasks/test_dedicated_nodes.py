from __future__ import annotations

import json
import os
import re
import unittest
import unittest.mock as mock

from tests.utils.role.play import PLAYBOOK

from ._dedicated import SERVICE, SETTING, STARTED, DedicatedCase, write_cluster

WAY_OUT = re.compile(
    r'set applications\.web-app-taiga\.services\.postgres\.(\w+): "([^"]+)"'
)


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestWhichNodeHoldsTheData(DedicatedCase, unittest.TestCase):
    nodes = ("node-a", "node-b")

    def test_a_node_outside_the_group_keeps_its_major_and_its_data(self) -> None:
        self.swarm("id-x", "postgres:18", {"node-x": "id-x"})
        run = self.deploy(move=False)
        self.assert_starts(run, "18", "id-x")
        self.assertIn("node-x", run["output"])

    def test_rests_do_not_stand_for_a_service_that_ran_elsewhere(self) -> None:
        write_cluster(self.volume("node-a"), "19", "19/docker")
        self.swarm("id-x", "postgres:18", {"node-x": "id-x"})
        (self.base / "running").unlink()
        run = self.deploy(move=False)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("did not look at: node-x", run["output"])
        self.assertIn(f"PostgreSQL 19 in {self.volume('node-a')}", run["output"])

    def bind(self, constraint: str) -> None:
        """Args:
        constraint: the one the stopped service has from now on.
        """
        template = {
            "ContainerSpec": {"Image": "postgres:18"},
            "Placement": {"Constraints": [constraint]},
        }
        self.answer("service", json.dumps({"Spec": {"TaskTemplate": template}}))

    def test_a_service_bound_to_a_gone_node_gets_a_command_that_binds_it(self) -> None:
        write_cluster(self.volume("node-a"), "18", "18/docker")
        self.swarm("id-old", "postgres:18", {})
        self.bind("node.id == id-old")
        (self.base / "running").unlink()
        run = self.deploy(move=False)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn(f"PostgreSQL 18 in {self.volume('node-a')}", run["output"])
        self.assertIn(
            "--constraint-rm 'node.id == id-old' --constraint-add node.id==<id>",
            run["output"],
        )

        self.bind("node.id==id-a")
        self.assert_starts(self.deploy(move=False), "18", "id-a")

    def test_the_output_shows_nothing_of_the_environment_of_the_service(self) -> None:
        write_cluster(self.volume("node-a"), "18", "18/docker")
        self.swarm("id-a", "postgres:18", {})
        with mock.patch.dict(os.environ, {"ANSIBLE_VERBOSITY": "2"}):
            run = self.deploy(move=False)
        self.assert_starts(run, "18", "id-a")
        self.assertIn('"Placement"', run["output"].replace("\\", ""))
        self.assertNotIn("POSTGRES_PASSWORD", run["output"])

    def test_the_setting_does_not_move_data_of_a_node_nobody_looked_at(self) -> None:
        self.swarm("id-x", "postgres:18", {"node-x": "id-x"})
        run = self.deploy(move=True)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("runs on node-x", run["output"])
        self.assertIn(f"set {SETTING}: false", run["output"])
        self.assertTrue((self.base / "running").exists())

    def test_the_node_that_runs_the_service_decides_between_two_majors(self) -> None:
        write_cluster(self.volume("node-a"), "19", "19/docker")
        write_cluster(self.volume("node-b"), "18", "18/docker")
        self.swarm("id-b", "postgres:18", {})
        self.assert_starts(self.deploy(move=False), "18", "id-b")

        self.swarm("id-a", "postgres:19", {})
        self.assert_starts(self.deploy(move=False), "19", "id-a")

    def test_two_majors_without_a_service_stop_and_name_both_places(self) -> None:
        write_cluster(self.volume("node-a"), "19", "19/docker")
        write_cluster(self.volume("node-b"), "18", "18/docker")
        self.swarm("", "", {})
        run = self.deploy(move=False)
        self.assertNotEqual(0, run["rc"], run["output"])
        for major, node in (("19", "node-a"), ("18", "node-b")):
            place = f"PostgreSQL {major} in {self.volume(node)} on {node}"
            self.assertIn(place, run["output"])
        self.assertIn(SERVICE, run["output"])
        self.assertNotIn(STARTED, run["output"])


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestTheWayOutOfANewerVolume(DedicatedCase, unittest.TestCase):
    def test_the_setting_the_stop_names_lets_the_next_deploy_run(self) -> None:
        write_cluster(self.volume("localhost"), "19", "19/docker")
        self.pinned = "18"
        stopped = self.deploy(move=False)
        self.assertNotEqual(0, stopped["rc"], stopped["output"])
        way_out = WAY_OUT.search(stopped["output"])
        self.assertIsNotNone(way_out, stopped["output"])

        self.own = dict([way_out.groups()])
        run = self.deploy(move=False)
        self.assert_starts(run, "19")


if __name__ == "__main__":
    unittest.main()
