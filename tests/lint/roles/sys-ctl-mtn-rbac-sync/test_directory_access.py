import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

RBAC_VARS = PROJECT_ROOT / "roles/sys-ctl-mtn-rbac-sync" / ROLE_FILE_VARS_MAIN
OPENLDAP_VARS = PROJECT_ROOT / "roles/svc-db-openldap" / ROLE_FILE_VARS_MAIN


class TestTheSyncDialsTheSocketOpenldapProvisionsThrough(unittest.TestCase):
    def test_the_sync_and_openldap_read_one_uri_key(self):
        openldap = load_yaml_any(str(OPENLDAP_VARS))["OPENLDAP_SERVER_URI"]
        rbac = load_yaml_any(str(RBAC_VARS))["RBAC_SYNC_LDAP_URI"]

        self.assertEqual(rbac, openldap)


if __name__ == "__main__":
    unittest.main()
