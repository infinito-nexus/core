from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any


class TestOwnerHandover(unittest.TestCase):
    def test_keycloak_hands_the_owner_group_over_before_openbao_reads_it(self) -> None:
        order = load_yaml_any(str(PROJECT_ROOT / "playbook-workspace.yml"))[0]["vars"][
            "workspace_roles"
        ]
        self.assertLess(order.index("web-app-keycloak"), order.index("web-app-openbao"))


if __name__ == "__main__":
    unittest.main()
