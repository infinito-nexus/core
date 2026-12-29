# covers: plugins/filter/dedicated_postgres.py
from __future__ import annotations

import json
import unittest
from typing import Any

from plugins.filter.dedicated_postgres import (
    dedicated_postgres_place,
    image_major,
)

SHARED = "/export/app_database"
LOCAL = "/local"
IDS = {"mgr-01": "id-m", "wrk-01": "id-w"}
NODES = ["id-m manager", "id-w worker", "id-x stranger"]


def _cluster(host: str, major: int | None, path: str) -> dict[str, Any]:
    """Args:
        host: the inventory host that was read.
        major: the major in the directory, ``None`` for an empty one.
        path: the directory; ``SHARED`` stands for the export.

    Returns:
        A registered result of ``cluster.py detect`` with 19 as the target.
    """
    plan: dict[str, Any] = {"state": "fresh"}
    if major is not None:
        plan = {"state": "upgrade", "major": major}
    if major == 19:
        plan = {"state": "current"}
    kind = "nfs" if path == SHARED else "volume"
    return {
        "stdout": json.dumps(plan),
        "_dedicated_directory": {
            "stat": {"path": path},
            "_dedicated_place": [{"_dedicated_node": host}, kind],
        },
    }


def _service(*constraints: str) -> dict[str, Any]:
    template = {
        "ContainerSpec": {"Image": "postgres:18"},
        "Placement": {"Constraints": list(constraints)},
    }
    return {"Spec": {"TaskTemplate": template}}


def _swarm(
    *clusters: dict[str, Any], shared_path: str = "", **answers: Any
) -> dict[str, Any]:
    known = [{"_dedicated_node": host, "stdout": f"{i}\n"} for host, i in IDS.items()]
    swarm = {"node_ids": known, "nodes": NODES, "tasks": [], "service": _service()}
    return dedicated_postgres_place(
        list(clusters), 19, shared_path, {**swarm, **answers}
    )


class TestImageMajor(unittest.TestCase):
    def test_the_major_comes_from_the_tag_alone(self) -> None:
        for image, major in {
            "postgres:18": 18,
            "postgres:18.1-alpine@sha256:19ab": 18,
            "registry:5000/library/app-database:17": 17,
            "registry:5000/postgres": 0,
            "postgres:latest": 0,
            "postgres@sha256:19ab": 0,
        }.items():
            with self.subTest(image=image):
                self.assertEqual(major, image_major(image))


class TestOneNode(unittest.TestCase):
    def test_no_data_is_fresh(self) -> None:
        for clusters in ([], [_cluster("host", None, LOCAL)], [{"skipped": True}]):
            with self.subTest(clusters=clusters):
                self.assertEqual(
                    "fresh", dedicated_postgres_place(clusters, 19)["state"]
                )

    def test_the_place_names_what_has_to_be_kept(self) -> None:
        place = dedicated_postgres_place([_cluster("host", 18, LOCAL)], 19)
        self.assertEqual(
            ("upgrade", 18, "host", "/local", ""),
            tuple(place[key] for key in ("state", "major", "host", "path", "node")),
        )

    def test_the_volume_hides_the_export_on_its_node(self) -> None:
        clusters = [_cluster("host", 18, SHARED), _cluster("host", 19, LOCAL)]
        place = dedicated_postgres_place(clusters, 19, SHARED)
        self.assertEqual(("current", "/local"), (place["state"], place["path"]))

    def test_an_empty_volume_leaves_the_export_visible(self) -> None:
        clusters = [_cluster("host", None, LOCAL), _cluster("host", 18, SHARED)]
        place = dedicated_postgres_place(clusters, 19, SHARED)
        self.assertEqual(("upgrade", SHARED), (place["state"], place["path"]))


class TestNodesOfDifferentMajors(unittest.TestCase):
    CLUSTERS = (_cluster("mgr-01", 19, LOCAL), _cluster("wrk-01", 18, LOCAL))

    def test_the_node_of_the_running_server_decides(self) -> None:
        for node, state, major in (("id-m", "current", 19), ("id-w", "upgrade", 18)):
            with self.subTest(node=node):
                place = _swarm(
                    *self.CLUSTERS, tasks=[f"{node} postgres:18 Running 3 hours ago"]
                )
                self.assertEqual(
                    (state, major, node),
                    (place["state"], place["major"], place["node"]),
                )

    def test_a_stopped_service_is_where_it_is_pinned(self) -> None:
        place = _swarm(*self.CLUSTERS, service=_service("node.id == id-w"))
        self.assertEqual((18, "wrk-01"), (place["major"], place["host"]))

    def test_a_task_that_does_not_run_decides_nothing(self) -> None:
        for tasks in ([], ["id-w postgres:18 Pending 2 seconds ago"]):
            with self.subTest(tasks=tasks):
                place = _swarm(*self.CLUSTERS, tasks=tasks)
                self.assertEqual("split", place["state"])
                self.assertEqual(
                    [
                        "PostgreSQL 19 in /local on mgr-01",
                        "PostgreSQL 18 in /local on wrk-01",
                    ],
                    place["places"],
                )

    def test_a_role_constraint_is_no_pin(self) -> None:
        place = _swarm(*self.CLUSTERS, service=_service("node.role == manager"))
        self.assertEqual("split", place["state"])


class TestNodesOfOneMajor(unittest.TestCase):
    CLUSTERS = (_cluster("mgr-01", 18, LOCAL), _cluster("wrk-01", 18, LOCAL))

    def test_the_major_is_known_and_the_place_is_not(self) -> None:
        place = _swarm(*self.CLUSTERS, nodes=NODES[:2])
        self.assertEqual(
            ("upgrade", 18, "", ""),
            tuple(place[key] for key in ("state", "major", "host", "node")),
        )

    def test_a_service_without_a_placement_is_bound_to_no_node(self) -> None:
        template = {"ContainerSpec": {"Image": "postgres:18"}, "Placement": None}
        service = {"Spec": {"TaskTemplate": template}}
        place = _swarm(*self.CLUSTERS, nodes=NODES[:2], service=service)
        self.assertEqual(
            ("upgrade", "", {}), (place["state"], place["lost_pin"], place["live"])
        )

    def test_the_running_server_names_the_place(self) -> None:
        place = _swarm(*self.CLUSTERS, tasks=["id-w postgres:18 Running 1 hour ago"])
        self.assertEqual(("wrk-01", "id-w"), (place["host"], place["node"]))


class TestExport(unittest.TestCase):
    CLUSTERS = (
        _cluster("mgr-01", 18, SHARED),
        _cluster("wrk-01", 18, SHARED),
    )

    def test_the_export_is_one_place_without_a_pin(self) -> None:
        place = _swarm(*self.CLUSTERS, shared_path=SHARED)
        self.assertEqual(("mgr-01", ""), (place["host"], place["node"]))
        self.assertEqual(1, len(place["places"]))

    def test_the_move_runs_where_the_server_does(self) -> None:
        place = _swarm(
            *self.CLUSTERS,
            shared_path=SHARED,
            tasks=["id-w postgres:18 Running 1 hour ago"],
        )
        self.assertEqual("wrk-01", place["host"])

    def test_a_server_outside_the_inventory_uses_the_same_export(self) -> None:
        place = _swarm(
            *self.CLUSTERS,
            shared_path=SHARED,
            tasks=["id-x postgres:18 Running 1 hour ago"],
        )
        self.assertEqual(
            ("upgrade", 18, "mgr-01", ""),
            tuple(place[key] for key in ("state", "major", "host", "node")),
        )


class TestNodeOutsideTheInventory(unittest.TestCase):
    def test_its_running_server_tells_the_major_and_keeps_the_node(self) -> None:
        for image, state, major in (
            ("postgres:18", "upgrade", 18),
            ("postgres:19", "current", 19),
            ("postgres:20", "newer", 20),
        ):
            with self.subTest(image=image):
                place = _swarm(tasks=[f"id-x {image} Running 5 days ago"])
                self.assertEqual(
                    (state, major, "id-x", True, "stranger"),
                    (
                        place["state"],
                        place["major"],
                        place["node"],
                        place["outside"],
                        place["live"]["name"],
                    ),
                )

    def test_its_server_outranks_rests_on_known_nodes(self) -> None:
        place = _swarm(
            _cluster("mgr-01", 19, LOCAL), tasks=["id-x postgres:18 Running 5 days ago"]
        )
        self.assertEqual((18, "id-x"), (place["major"], place["node"]))

    def test_a_stopped_service_without_known_data_is_unseen(self) -> None:
        place = _swarm(_cluster("mgr-01", None, LOCAL))
        self.assertEqual(("unseen", ["stranger"]), (place["state"], place["strangers"]))

    def test_rests_on_a_known_node_do_not_stand_for_a_stopped_service(self) -> None:
        for tasks in ([], ["id-x postgres:18 Starting 2 seconds ago"]):
            with self.subTest(tasks=tasks):
                place = _swarm(_cluster("mgr-01", 19, LOCAL), tasks=tasks)
                self.assertEqual(
                    ("unseen", ["PostgreSQL 19 in /local on mgr-01"], ["stranger"]),
                    (place["state"], place["places"], place["strangers"]),
                )

    def test_a_stopped_service_uses_the_export_wherever_it_ran(self) -> None:
        place = _swarm(_cluster("mgr-01", 18, SHARED), shared_path=SHARED)
        self.assertEqual(("upgrade", "mgr-01"), (place["state"], place["host"]))

    def test_an_image_without_a_major_is_unseen(self) -> None:
        place = _swarm(tasks=["id-x postgres:latest Running 5 days ago"])
        self.assertEqual("unseen", place["state"])

    def test_a_pin_to_a_node_that_is_gone_is_unseen_and_named(self) -> None:
        clusters = (_cluster("mgr-01", 18, LOCAL), _cluster("wrk-01", 19, LOCAL))
        for nodes in (NODES[:2], [*NODES[:2], "id-old worker"]):
            for held in (clusters[:1], clusters, ()):
                with self.subTest(nodes=nodes, held=len(held)):
                    place = _swarm(
                        *held, nodes=nodes, service=_service("node.id == id-old")
                    )
                    self.assertEqual(
                        ("unseen", "node.id == id-old", ""),
                        (place["state"], place["lost_pin"], place["node"]),
                    )

    def test_a_pin_to_a_gone_node_does_not_matter_on_the_export(self) -> None:
        place = _swarm(
            _cluster("mgr-01", 18, SHARED),
            shared_path=SHARED,
            nodes=NODES[:2],
            service=_service("node.id == id-old"),
        )
        self.assertEqual(("upgrade", "mgr-01"), (place["state"], place["host"]))

    def test_a_pin_to_a_listed_node_outside_the_inventory_counts(self) -> None:
        place = _swarm(service=_service("node.id == id-x"))
        self.assertEqual(
            ("upgrade", "id-x", ""),
            (place["state"], place["node"], place["lost_pin"]),
        )

    def test_a_first_deploy_starts_beside_strangers(self) -> None:
        self.assertEqual("fresh", _swarm(service={})["state"])


if __name__ == "__main__":
    unittest.main()
