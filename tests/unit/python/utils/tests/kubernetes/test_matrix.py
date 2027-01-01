# covers: default.env inventories/development/default.yml group_vars/all/08_networks.yml
from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from cli.administration.inventory.validate.topology import (
    validate_kubernetes_topology,
)
from plugins.lookup.container_dns import bridge_address, resolve_container_dns
from utils import PROJECT_ROOT
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.env.parser import parse_static_env
from utils.tests.kubernetes import matrix

ENV = {
    **parse_static_env(PROJECT_ROOT / "default.env"),
    "SWARM_NAME": "t",
    "INFINITO_SWARM_DB_TOPOLOGY": "ha",
    "BACKUP_NODE": "t-backup",
}


class TestLabVariables(unittest.TestCase):
    def test_a_container_asks_its_node_for_the_domain_of_the_lab_first(self) -> None:
        variables = {
            **load_yaml_any(str(PROJECT_ROOT / "group_vars/all/08_networks.yml")),
            **matrix.lab_variables(ENV),
            "networks": {"internet": {"dns": "192.0.2.1"}},
        }
        self.assertEqual(
            [bridge_address(variables), "192.0.2.1"], resolve_container_dns(variables)
        )


class TestJoinNodes(unittest.TestCase):
    def test_the_lab_is_a_valid_cluster_of_three_servers_and_a_worker(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            devices = Path(folder) / "devices.yml"
            app = {"hosts": {"t-swarm-mgr-01": {}}}
            dump_yaml(str(devices), {"all": {"children": {"web-app-x": app}}})
            matrix.join_nodes(devices, ENV)
            children = load_yaml_any(str(devices))["all"]["children"]
            self.assertEqual([], validate_kubernetes_topology(folder))
            outside = load_yaml_any(str(devices.parent / matrix.OUTSIDE))
        self.assertEqual(app, children["web-app-x"])
        self.assertEqual(3, len(children["svc-k3s-server"]["hosts"]))
        members = children["svc-k3s-member"]["hosts"]
        asking = outside["all"]["children"]["lab-outside"]["hosts"]
        self.assertEqual(["t-backup"], list(asking))
        self.assertNotIn("t-backup", members)
        self.assertEqual(
            ENV["INFINITO_SWARM_WRK1_IP"], members["t-swarm-wrk-01"]["k3s_node_ip"]
        )
        self.assertEqual(4, len({host["k3s_node_ip"] for host in members.values()}))


class TestMain(unittest.TestCase):
    def run_plan(
        self, plan: list[tuple], codes: list[int], app_id: str = "svc-k3s-member"
    ) -> tuple[int, list[str]]:
        """
        Args:
            plan: the rounds the planner returns.
            codes: exit status of every step in order.
            app_id: the application the lab deploys.

        Returns:
            The exit status of the run and the labels of its steps.
        """
        with (
            mock.patch.dict(
                os.environ,
                {**ENV, "APP_ID": app_id, "INFINITO_INVENTORY_DIR": "/inv"},
            ),
            mock.patch.object(matrix.customer, "prove", return_value="/customer"),
            mock.patch.object(matrix, "plan_dev_inventory_matrix", return_value=plan),
            mock.patch.object(matrix, "variant_scope", return_value=[]),
            mock.patch.object(matrix, "pin_deploy_image"),
            mock.patch.object(matrix, "join_nodes"),
            mock.patch.object(matrix, "run_step", side_effect=codes) as steps,
        ):
            rc = matrix.main([])
        return rc, [call.kwargs["label"] for call in steps.call_args_list]

    def test_the_second_deploy_is_an_update(self) -> None:
        plan = [(0, "/inv", {"svc-k3s-member": 0}, ("svc-k3s-member",), ())]
        self.assertEqual(
            (0, ["provision inventory (/inv)", "initial pass", "update pass"]),
            self.run_plan(plan, [0, 0, 0]),
        )

    def test_the_app_of_the_proof_is_tried_and_deployed_for_a_customer(self) -> None:
        plan = [(0, "/inv", {matrix.PROOF_APP: 0}, (matrix.PROOF_APP,), ())]
        rc, labels = self.run_plan(plan, [0, 0, 0, 0, 5], matrix.PROOF_APP)
        self.assertEqual(5, rc)
        self.assertEqual(
            [
                "try the pods of the proxy and the app",
                "deploy with the account of a customer",
            ],
            labels[3:],
        )

    def test_the_backup_saves_and_restores_the_app_beside_it(self) -> None:
        plan = [(0, "/inv", {matrix.BACKUP_APP: 0}, (matrix.BACKUP_APP,), ())]
        proof = "save an app, change it and bring it back"
        for codes in ([0, 0, 0, 0], [0, 0, 0, 2]):
            with self.subTest(codes=codes):
                rc, labels = self.run_plan(plan, codes, matrix.BACKUP_APP)
                self.assertEqual((codes[-1], [proof]), (rc, labels[3:]))
        rc, labels = self.run_plan(plan, [0, 0, 5], matrix.BACKUP_APP)
        self.assertEqual((5, 3), (rc, len(labels)))

    def test_an_empty_engine_gets_its_logins_before_its_databases(self) -> None:
        named = {
            "INFINITO_DEPLOY_MODE": "kubernetes",
            "SWARM_LAB_CONSUMER": "web-app-x",
        }
        plan = [(0, "/inv", {matrix.BACKUP_APP: 0}, (matrix.BACKUP_APP,), ())]
        order = [
            "save a database and lose its engine",
            "deploy into the empty engine",
            "bring the database back",
        ]
        for broken in range(4):
            codes = [0, 0, 0, *(int(place == broken) for place in range(3))]
            with self.subTest(broken=broken), mock.patch.dict(os.environ, named):
                rc, labels = self.run_plan(plan, codes, matrix.BACKUP_APP)
                self.assertEqual(
                    (int(broken < 3), order[: broken + 1]), (rc, labels[3:])
                )

    def test_the_drill_learns_the_app_of_the_proof_without_a_deploy(self) -> None:
        said = io.StringIO()
        with (
            mock.patch.object(matrix, "PROOF_APP", "web-app-x"),
            mock.patch.object(matrix, "plan_dev_inventory_matrix") as plan,
            contextlib.redirect_stdout(said),
        ):
            self.assertEqual(0, matrix.main(["--proof-app"]))
        self.assertEqual("web-app-x\n", said.getvalue())
        plan.assert_not_called()

    def test_pods_that_fail_the_proof_end_the_run(self) -> None:
        plan = [(0, "/inv", {matrix.PROOF_APP: 0}, (matrix.PROOF_APP,), ())]
        rc, labels = self.run_plan(plan, [0, 0, 0, 2], matrix.PROOF_APP)
        self.assertEqual((2, 4), (rc, len(labels)))

    def test_a_failed_deploy_is_not_updated(self) -> None:
        plan = [(0, "/inv", {}, (), ())]
        rc, labels = self.run_plan(plan, [0, 4])
        self.assertEqual(4, rc)
        self.assertNotIn("update pass", labels)

    def test_several_variants_are_refused(self) -> None:
        plan = [(0, "/inv-0", {}, (), ()), (1, "/inv-1", {}, (), ())]
        with self.assertRaisesRegex(SystemExit, "pin one"):
            self.run_plan(plan, [])


if __name__ == "__main__":
    unittest.main()
