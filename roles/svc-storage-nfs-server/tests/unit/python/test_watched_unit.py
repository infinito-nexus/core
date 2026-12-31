# covers: roles/svc-storage-nfs-server/meta/services.yml roles/svc-storage-nfs-server/vars/main.yml utils/roles/applications/wazuh/ruleset.py
from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_any
from utils.roles.applications.wazuh.ruleset import watched_applications
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = "svc-storage-nfs-server"
ROLES_DIR = PROJECT_ROOT / "roles"


class TestWatchedUnit(unittest.TestCase):
    def test_wazuh_reads_the_server_the_role_starts(self) -> None:
        services = load_yaml_any(str(ROLES_DIR / ROLE / ROLE_FILE_META_SERVICES))
        started = load_yaml_any(str(ROLES_DIR / ROLE / ROLE_FILE_VARS_MAIN))
        for flavor, names in started["SVC_STORAGE_NFS_SERVER_SERVICE"].items():
            with self.subTest(flavor=flavor):
                (watched,) = watched_applications(
                    [ROLE],
                    lambda _role: services["nfs-server"]["monitoring"],
                    ROLES_DIR,
                    "events",
                    deployed=str,
                    flavor_of=lambda _role, flavor=flavor: flavor,
                )
                self.assertIn(
                    watched["unit"].removesuffix(".service"),
                    [name.removesuffix(".service") for name in names.values()],
                )


if __name__ == "__main__":
    unittest.main()
