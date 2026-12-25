from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.services.registry import (
    build_service_registry_from_roles_dir,
    resolve_service_dependency_roles_from_config,
)
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLES = PROJECT_ROOT / "roles"
LEGAL = "web-svc-legal"
BAR = "menu"


class TestLegalPullsThePlatformBar(unittest.TestCase):
    def test_deploying_the_legal_pages_deploys_the_bar_provider(self) -> None:
        registry = build_service_registry_from_roles_dir(ROLES)
        services = load_yaml_any(str(ROLES / LEGAL / ROLE_FILE_META_SERVICES))
        pulled = resolve_service_dependency_roles_from_config(
            {"services": services}, registry
        )
        self.assertIn(
            registry[BAR]["role"],
            pulled,
            "the deploy check of web-svc-legal fails every site without a "
            "native legal entry unless the platform bar is deployed with it",
        )


if __name__ == "__main__":
    unittest.main()
