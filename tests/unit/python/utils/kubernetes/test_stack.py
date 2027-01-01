# covers: utils/kubernetes/stack.py
from __future__ import annotations

import json
import unittest
import unittest.mock as mock
from typing import Any

from utils.kubernetes import stack as stack_module
from utils.kubernetes.stack import KINDS, Stack, deploy
from utils.kubernetes.status import HEALTHY, INCOMPLETE, RESTARTED

LABELS = {"infinito.nexus/role": "svc-db-x"}
CLUSTER = "Cluster.postgresql.cnpg.io"
DATABASE = "Database.postgresql.cnpg.io"


class Held:
    """
    Args:
        rows: the objects of the namespace as ``kind name generation version
            storage``.
    """

    def __init__(self, *rows: str) -> None:
        self.rows = rows
        self.calls: list[list[str]] = []

    def __call__(self, arguments: list[str], _data: str | None = None) -> str:
        self.calls.append(arguments)
        if arguments[:2] == ["get", "namespace"]:
            return json.dumps({"metadata": {"labels": LABELS}})
        if arguments[0] == "get" and "," in arguments[1]:
            return "\n".join(self.rows)
        return json.dumps({"items": []})

    def selectors(self) -> set[str]:
        return {
            call[call.index("--selector") + 1]
            for call in self.calls
            if "--selector" in call
        }

    def deleted(self) -> list[str]:
        return [
            item
            for call in self.calls
            if call[0] == "delete"
            for item in call
            if "/" in item
        ]


def _deploy(held: Held, **settings: Any) -> None:
    stack = Stack(held, "svc-db-x", LABELS, (*KINDS, DATABASE), **settings)
    deploy(stack, {"base": [], "waves": []}, 60, 60, recreate=False)


class TestPart(unittest.TestCase):
    def test_a_part_sees_its_own_objects_only(self) -> None:
        own = "infinito.nexus/role=svc-db-x"
        for part, wanted in (
            (None, own),
            ("", f"{own},!infinito.nexus/part"),
            ("web-app-a", f"{own},infinito.nexus/part=web-app-a"),
        ):
            with self.subTest(part=part):
                held = Held()
                _deploy(held, part=part)
                self.assertEqual({wanted}, held.selectors())


class Restarting:
    """
    Args:
        looks: the restart the pod of the instance has made, per look at the pods.
    """

    def __init__(self, *looks: str) -> None:
        self.looks = list(looks)
        self.asked = "old"

    def __call__(self, arguments: list[str], data: str | None = None) -> str:
        if arguments[0] == "apply":
            (item,) = json.loads(data or "")["items"]
            self.asked = item["metadata"]["annotations"][RESTARTED]
        if arguments[:2] == ["get", "namespace"]:
            return json.dumps({"metadata": {"labels": LABELS}})
        if arguments[0] == "get" and "," in arguments[1]:
            return f"Cluster main 1 5 <none> {self.asked}"
        if arguments[:2] == ["get", "pod"]:
            marks = {"cnpg.io/cluster": "main", "cnpg.io/podRole": "instance"}
            notes = {RESTARTED: self.looks.pop(0)}
            pod = {"name": "main-1", "labels": marks, "annotations": notes}
            pod["creationTimestamp"] = "2026-12-27T10:00:00Z"
            return json.dumps({"items": [{"metadata": pod}]})
        if arguments[:2] == ["get", f"{CLUSTER.lower()}/main"]:
            ready = {"type": "Ready", "status": "True", "observedGeneration": 1}
            status = {"phase": HEALTHY, "readyInstances": 1, "conditions": [ready]}
            return json.dumps({**_restarted(self.asked), "status": status})
        return json.dumps({"items": []})


def _restarted(mark: str) -> dict[str, Any]:
    return {
        "kind": "Cluster",
        "metadata": {"name": "main", "generation": 1, "annotations": {RESTARTED: mark}},
        "spec": {"instances": 1},
    }


class TestRestart(unittest.TestCase):
    def _changed(self, held: Restarting, mark: str) -> list[str]:
        stack = Stack(held, "svc-db-x", LABELS, (*KINDS, CLUSTER), part="")
        manifests = {"base": [], "waves": [[_restarted(mark)]]}
        with mock.patch.object(stack_module.time, "sleep"):
            changed, _gone, _unmet = deploy(stack, manifests, 60, 60, recreate=False)
        return changed

    def test_a_restart_is_a_change_and_the_deploy_waits_for_it(self) -> None:
        held = Restarting("old", "old", "new")
        self.assertEqual(["Cluster/main"], self._changed(held, "new"))
        self.assertEqual([], held.looks)

    def test_the_same_restart_changes_nothing(self) -> None:
        self.assertEqual([], self._changed(Restarting("old"), "old"))


class TestLostServer(unittest.TestCase):
    def test_the_deploy_goes_on_without_the_instance_on_it(self) -> None:
        ready = {"type": "Ready", "status": "False", "observedGeneration": 1}
        status = {"phase": INCOMPLETE, "readyInstances": 2, "conditions": [ready]}
        item = {**_restarted("same"), "spec": {"instances": 3}, "status": status}
        marks = {"cnpg.io/cluster": "main", "cnpg.io/podRole": "instance"}
        notes = {RESTARTED: "same"}
        pods = [
            {
                "metadata": {"name": server, "labels": marks, "annotations": notes},
                "spec": {"nodeName": server},
            }
            for server in ("s1", "s2", "s3")
        ]

        def run(arguments: list[str], _data: str | None = None) -> str:
            return json.dumps({"items": pods} if arguments[1] == "pod" else item)

        for lost, waiting in (([], ["main"]), (["s3"], [])):
            with self.subTest(lost=lost):
                stack = Stack(run, "x", LABELS, (*KINDS, CLUSTER), part="", lost=lost)
                late, _pods, _error = stack.look(["cluster/main"], [item], [])
                self.assertEqual(waiting, [one["metadata"]["name"] for one in late])

    def test_the_deploy_goes_on_without_the_replica_on_it(self) -> None:
        marks = {"app": "main"}
        item = {
            "kind": "StatefulSet",
            "metadata": {"name": "main", "generation": 1},
            "spec": {"replicas": 3, "template": {"metadata": {"labels": marks}}},
            "status": {
                "observedGeneration": 1,
                "updateRevision": "new",
                "replicas": 3,
                "updatedReplicas": 3,
                "availableReplicas": 2,
            },
        }
        labels = {**marks, "controller-revision-hash": "new"}
        pods = [
            {
                "metadata": {"name": server, "labels": labels},
                "spec": {"nodeName": server},
                "status": {"conditions": [{"type": "Ready", "status": ready}]},
            }
            for server, ready in (("s1", "True"), ("s2", "True"), ("s3", "Unknown"))
        ]

        def run(arguments: list[str], _data: str | None = None) -> str:
            return json.dumps({"items": pods} if arguments[1] == "pod" else item)

        for lost, waiting in (([], ["main"]), (["s3"], [])):
            with self.subTest(lost=lost):
                stack = Stack(run, "x", LABELS, KINDS, part="", lost=lost)
                late, _pods, _error = stack.look(["statefulset/main"], [item], [])
                self.assertEqual(waiting, [one["metadata"]["name"] for one in late])


class TestPods(unittest.TestCase):
    def _call(self, part: str | None) -> list[str]:
        held = Held()
        Stack(held, "svc-db-x", LABELS, KINDS, part=part).pods()
        return held.calls[-1]

    def test_the_deploy_of_an_app_looks_at_its_own_pods_only(self) -> None:
        self.assertIn("--selector", self._call(None))

    def test_the_deploy_of_an_engine_sees_the_pods_of_its_operator(self) -> None:
        self.assertNotIn("--selector", self._call(""))


class TestKept(unittest.TestCase):
    ROWS = ("Database app 1 5 <none>", "Secret app-login <none> 6 <none>")

    def test_an_object_that_is_gone_from_the_manifests_is_deleted(self) -> None:
        held = Held(*self.ROWS)
        _deploy(held)
        self.assertEqual(
            ["database.postgresql.cnpg.io/app", "secret/app-login"], held.deleted()
        )

    def test_a_kind_that_holds_data_stays(self) -> None:
        held = Held(*self.ROWS)
        _deploy(held, kept=["Database"])
        self.assertEqual(["secret/app-login"], held.deleted())


if __name__ == "__main__":
    unittest.main()
