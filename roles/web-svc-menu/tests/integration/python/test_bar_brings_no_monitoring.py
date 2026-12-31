from __future__ import annotations

import unittest

from cli.administration.deploy.development.inventory.planner import (
    plan_dev_inventory_matrix,
)
from utils.cache.applications import get_variants
from utils.cache.files import PROJECT_ROOT

_ROLES_DIR = str(PROJECT_ROOT / "roles")
_MONITORING = "web-app-prometheus"
_BAR = "web-svc-menu"


class TestBarBringsNoMonitoring(unittest.TestCase):
    def test_a_round_without_monitoring_stays_without_it(self) -> None:
        variants = get_variants(roles_dir=_ROLES_DIR, readonly=True)
        checked = 0
        for primary in ("web-svc-cdn", "web-app-wordpress"):
            plan = plan_dev_inventory_matrix(
                roles_dir=_ROLES_DIR,
                primary_apps=[primary],
                base_inventory_dir="/tmp/bar-brings-no-monitoring",
            )
            for round_index, _inv, round_variants, include, *_ in plan:
                wanted = any(
                    variants[role][round_variants[role]]["services"]
                    .get("prometheus", {})
                    .get("enabled")
                    is True
                    for role in include
                    if role not in (_BAR, _MONITORING) and role in round_variants
                )
                if _BAR not in include or wanted:
                    continue
                checked += 1
                with self.subTest(primary=primary, round=round_index):
                    self.assertNotIn(_MONITORING, include)
        self.assertGreater(checked, 1)


if __name__ == "__main__":
    unittest.main()
