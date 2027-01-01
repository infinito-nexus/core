# covers: roles/svc-db-mariadb/** plugins/lookup/image.py library/kubernetes_image.py
from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_str
from utils.modes import KUBERNETES
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

from ._engine import tasks, value
from ._render import templated

ROLE = "svc-db-mariadb"
IN_THE_CLUSTER = "engine:in-the-cluster"


class TestMariadbImage(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        compose = load_yaml_str(templated(ROLE, ROLE_FILE_TEMPL_COMPOSE, KUBERNETES))
        (cls.built,) = [
            service["image"]
            for service in compose["services"].values()
            if "build" in service
        ]

    def test_the_image_that_is_built_is_handed_to_the_cluster(self) -> None:
        (handed,) = [
            task["vars"]["engine_image"]
            for task in tasks(ROLE, "utils/kubernetes_image.yml")
            if "engine_image" in task.get("vars", {})
        ]
        self.assertEqual(self.built, value(ROLE, handed))

    def test_the_instances_run_what_the_cluster_calls_it(self) -> None:
        found = value(
            ROLE, "{{ MARIADB_CLUSTER_FOUND.image }}", engine_image_held=IN_THE_CLUSTER
        )
        self.assertEqual(IN_THE_CLUSTER, found)


if __name__ == "__main__":
    unittest.main()
