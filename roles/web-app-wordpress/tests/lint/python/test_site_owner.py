from __future__ import annotations

import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

MANAGER_OPS = (
    PROJECT_ROOT / "roles" / "web-app-wordpress" / "tasks" / "07_manager_ops.yml"
)


class TestSiteOwnerTaskOrder(unittest.TestCase):
    def test_the_deploy_reserves_sites_after_installing_the_mapper(self):
        includes = [
            task.get("include_tasks") for task in load_yaml_any(str(MANAGER_OPS))
        ]
        self.assertLess(
            includes.index("04_mu_plugins.yml"), includes.index("05_site_owners.yml")
        )


if __name__ == "__main__":
    unittest.main()
