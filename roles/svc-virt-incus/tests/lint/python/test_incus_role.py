from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "svc-virt-incus"
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
SERVICES = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES), default_if_missing={})


class TestIncusHost(unittest.TestCase):
    def test_default_pool_is_copy_on_write(self):
        self.assertIn(
            SERVICES["incus"]["storage_pool"]["driver"], VARS["INCUS_COW_DRIVERS"]
        )


if __name__ == "__main__":
    unittest.main()
