from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"
SHARED = "provision-shared"


class TestTheSharedPolicyRetirement(unittest.TestCase):
    def test_no_template_or_policy_list_brings_the_shared_policy_back(self) -> None:
        variables = load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))
        self.assertNotIn(SHARED, variables["OPENBAO_TENANCY_POLICIES"])
        self.assertFalse(
            (ROLE_DIR / "templates/policies" / f"{SHARED}.hcl.j2").exists()
        )


if __name__ == "__main__":
    unittest.main()
