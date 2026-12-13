from __future__ import annotations

import unittest

from plugins.lookup.stack_batch import BRIDGE, plan
from utils.cache.files import PROJECT_ROOT
from utils.roles.applications.services.registry import (
    build_service_registry_from_roles_dir,
    ordered_primary_service_entries,
)
from utils.roles.order import ordered_roles
from utils.roles.stage import stage_groups


class TestStackBatchPlanTree(unittest.TestCase):
    def test_the_tree_plans_every_bridged_role_once_and_admits_it(self) -> None:
        roles_dir = PROJECT_ROOT / "roles"
        bridged = [
            path.relative_to(roles_dir).parts[0]
            for path in roles_dir.glob(f"*/{BRIDGE}")
        ]
        ordered = ordered_primary_service_entries(
            build_service_registry_from_roles_dir(roles_dir), roles_dir
        )
        server = [
            entry["app"]
            for group in stage_groups("server")
            for entry in ordered_roles(str(roles_dir), group)
        ]
        everything = [entry["role"] for entry in ordered] + server
        planned = plan(
            roles_dir,
            ordered,
            [entry["id"] for entry in ordered],
            [],
            everything,
            {role: ["h"] for role in everything},
            [],
            tls_mode=lambda _app: "off",
        )
        self.assertTrue(bridged)
        self.assertCountEqual([entry["role"] for entry in planned], bridged)
        self.assertEqual([entry for entry in planned if entry["errors"]], [])


if __name__ == "__main__":
    unittest.main()
