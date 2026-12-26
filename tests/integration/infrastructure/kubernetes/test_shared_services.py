# covers: roles/** tests/integration/infrastructure/kubernetes/** utils/** group_vars/** plugins/**
from __future__ import annotations

import unittest

from ._render import shared

JOBS = (("web-app-opentalk", 1), ("web-app-espocrm", 1), ("web-app-akaunting", 0))
PROVIDERS = {
    "svc-db-mariadb",
    "svc-db-postgres",
    "svc-db-redis",
    "web-app-keycloak",
    "web-svc-seaweedfs",
}


class TestSharedServices(unittest.TestCase):
    def test_the_rights_know_every_service_of_the_shared_template(self) -> None:
        seen = set()
        for role, variant in JOBS:
            with self.subTest(role):
                yielded, known = shared(role, variant)
                self.assertEqual(yielded, set(known))
                seen |= {provider for provider, _key in known.values()}
        self.assertEqual(PROVIDERS, seen, "pick jobs that take from every provider")


if __name__ == "__main__":
    unittest.main()
