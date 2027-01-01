# covers: roles/svc-db-openldap/tasks/09_kubernetes.yml roles/svc-db-openldap/tasks/_kubernetes_*.yml roles/svc-db-openldap/filter_plugins/openldap_kubernetes.py utils/roles/db/openldap_cluster.py
"""The deploy makes the first directory once and loses none unnoticed."""

from __future__ import annotations

import copy
import json
import unittest
from typing import Any

from ._deploy import Done, deploy, pod_on
from ._engine import server
from .test_openldap_cluster import FIRST, IMAGE, ROLE, _objects, _value

READ = (
    "OPENLDAP_CLUSTER",
    "OPENLDAP_CLUSTER_KINDS",
    "OPENLDAP_CLUSTER_LABELS",
    "OPENLDAP_CLUSTER_SETTINGS",
    "OPENLDAP_LAST_INSTANCE",
    "OPENLDAP_NETWORK_SWITCH_PUBLIC",
    "OPENLDAP_VERSION",
    "LDAP",
)
NAMES = ("openldap-0", "openldap-1", "openldap-2")
EMPTY = {name: [] for name in NAMES}


class TestOpenldapDeploy(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.variables = {
            **{
                name: json.loads(_value(f"{{{{ {name} | to_json }}}}")) for name in READ
            },
            "engine_servers": [
                *(server(name, "9.99") for name in "abc"),
                {"kind": "StorageClass", "metadata": {"name": "local-path"}},
            ],
            "engine_image_held": IMAGE,
            "entity_name": "openldap",
        }

    def _held(self, directory: str, ready: int) -> list[dict[str, Any]]:
        workload = _objects(directory=directory)["StatefulSet", "openldap"]
        return [{**workload, "status": {"readyReplicas": ready}}]

    def _deploy(
        self,
        held: list[dict[str, Any]],
        *restored: str,
        settings: dict[str, Any] | None = None,
        servers: list[dict[str, Any]] | None = None,
        later: list[dict[str, Any]] | None = None,
        silent: str = "",
        **answers: list[str],
    ) -> Done:
        named = {name.replace("_", "-"): found for name, found in answers.items()}
        changed = {
            "OPENLDAP_CLUSTER_SETTINGS": settings,
            "engine_servers": servers,
        }
        return deploy(
            ROLE,
            "09_kubernetes.yml",
            {**self.variables, **{k: v for k, v in changed.items() if v}},
            held,
            {k: v for k, v in {**EMPTY, **named}.items() if k != silent},
            left_out=("_image_files.yml", "_kubernetes_provision.yml"),
            restored=restored,
            later=later or (),
        )

    def test_the_first_deploy_makes_one_directory_on_one_instance(self) -> None:
        done = self._deploy([])
        self.assertEqual(0, done.code, done.said)
        before, load, after = done.calls
        self.assertEqual("apply", before)
        self.assertRegex(load, "^load openldap-2 [0-9a-f]{16}$")
        self.assertEqual(f"apply {load.split()[-1]}", after)

    def test_a_deploy_after_one_that_broke_off_takes_over_what_is_there(self) -> None:
        done = self._deploy(self._held("", 3), openldap_2=[FIRST])
        self.assertEqual(0, done.code, done.said)
        self.assertEqual(["apply", f"apply {FIRST}"], done.calls)

    def test_a_second_deploy_makes_no_directory(self) -> None:
        done = self._deploy(self._held(FIRST, 3))
        self.assertEqual(0, done.code, done.said)
        self.assertEqual([f"apply {FIRST}"], done.calls)

    def test_a_directory_that_was_restored_meanwhile_stays(self) -> None:
        done = self._deploy(self._held(FIRST, 3), FIRST, "e" * 16)
        self.assertNotEqual(0, done.code)
        self.assertIn("got another directory", " ".join(done.said.split()))
        self.assertEqual([], done.calls)

    def test_new_passwords_end_all_instances_only_while_every_server_answers(
        self,
    ) -> None:
        settings = copy.deepcopy(self.variables["OPENLDAP_CLUSTER_SETTINGS"])
        for name in settings["internal"]:
            settings["internal"][name] = "another-word"
        (workload,) = self._held(FIRST, 3)
        marks = workload["spec"]["template"]["metadata"]["labels"]
        pods = [
            pod_on(place, name, marks) for name, place in zip(NAMES, "abc", strict=True)
        ]
        servers = copy.deepcopy(self.variables["engine_servers"])
        ends = [
            "scale statefulset/openldap",
            "wait pods",
            f"apply {FIRST}",
        ]
        for lost, ready, calls in (
            (False, 3, ends),
            (True, 2, ends[-1:]),
            (True, 1, ends[-1:]),
        ):
            for condition in servers[0]["status"]["conditions"]:
                condition["status"] = "Unknown" if lost else "True"
            workload["status"]["readyReplicas"] = ready
            with self.subTest(lost=lost, ready=ready):
                done = self._deploy(
                    [workload, *pods], settings=settings, servers=servers
                )
                self.assertEqual((0, calls), (done.code, done.calls), done.said)
                (after,) = [i for i in done.held if i["kind"] == "StatefulSet"]
                self.assertEqual(lost, after["spec"] == workload["spec"])

        workload["status"]["readyReplicas"] = 3
        done = self._deploy([workload, *pods], settings=settings, later=servers)
        self.assertNotEqual(0, done.code)
        self.assertIn("does not answer any more", " ".join(done.said.split()))
        self.assertEqual([], done.calls)

    def test_a_silent_instance_that_may_hold_the_directory_is_named(self) -> None:
        done = self._deploy(self._held(FIRST, 0), silent=NAMES[1])
        self.assertEqual(0, done.code, done.said)
        said = " ".join(done.said.split())
        self.assertIn(f"{NAMES[1]} does not answer", said)
        self.assertIn("restore the directory from a backup", said)
        done = self._deploy(self._held(FIRST, 0), silent=NAMES[1], openldap_2=[FIRST])
        self.assertNotIn("does not answer", " ".join(done.said.split()))

    def test_a_cluster_that_lost_its_directory_is_left_as_it_is(self) -> None:
        done = self._deploy(self._held(FIRST, 0))
        self.assertNotEqual(0, done.code)
        self.assertIn("Restore it from a backup", " ".join(done.said.split()))
        self.assertEqual([], done.calls)


if __name__ == "__main__":
    unittest.main()
