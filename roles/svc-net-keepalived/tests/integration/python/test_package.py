# covers: roles/svc-net-keepalived/** tasks/stages/03_destructor.yml plugins/lookup/package_batch.py utils/packages/batch.py utils/roles/invocations.py
from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from plugins.lookup.package_batch import LookupModule
from utils.tests.caches import reset_caches

GROUPS = ["web-app-dashboard"]


class TestPackage(unittest.TestCase):
    def setUp(self) -> None:
        reset_caches(files_changed=False)
        self.addCleanup(reset_caches, files_changed=False)

    def test_a_host_outside_the_group_does_not_install_keepalived(self) -> None:
        lookup = LookupModule()
        lookup._loader = DataLoader()
        lookup._templar = Templar(loader=lookup._loader)
        variables = {
            "applications": {},
            "users": {},
            "DOMAIN_PRIMARY": "infinito.test",
            "SYSTEM_EMAIL_DOMAIN": "infinito.test",
            "DIR_COMPOSITIONS": "/opt/compose/",
            "group_names": GROUPS,
        }

        (batch,) = lookup.run([GROUPS], variables=variables)

        self.assertIn("openssl", batch)
        self.assertNotIn("keepalived", batch)


if __name__ == "__main__":
    unittest.main()
