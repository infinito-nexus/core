# covers: utils/kubernetes/roles.py
from __future__ import annotations

import tempfile
import unittest
import unittest.mock
from pathlib import Path

from utils.cache.yaml import dump_yaml
from utils.kubernetes import roles
from utils.modes import KUBERNETES
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE


class TestKubernetesRoles(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patch = unittest.mock.patch.object(roles, "PROJECT_ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def _role(self, name: str, *, stack: bool = True, **mode: bool) -> None:
        role = self.root / "roles" / name
        (role / "meta").mkdir(parents=True)
        services = {entity_name(name): {"modes": {KUBERNETES: mode}}}
        dump_yaml(role / ROLE_FILE_META_SERVICES, services)
        if stack:
            (role / "templates").mkdir()
            (role / ROLE_FILE_TEMPL_COMPOSE).touch()

    def test_only_enabled_roles_with_containers_stay(self) -> None:
        self._role("web-app-started", enabled=True)
        self._role("svc-db-engine", enabled=True, own_cluster=True)
        self._role("web-app-stopped", enabled=False)
        self._role("web-app-bare-host", stack=False, enabled=True)
        names = [
            "web-app-started",
            "web-app-stopped",
            "web-app-bare-host",
            "web-app-unknown",
            "svc-db-engine",
        ]
        self.assertEqual(
            ["svc-db-engine", "web-app-started"], roles.kubernetes_roles(names)
        )


class TestSandboxedRoles(unittest.TestCase):
    def test_a_role_needs_the_sandbox_for_itself_or_for_the_agents_it_starts(
        self,
    ) -> None:
        applications = {
            "web-app-agent": {"services": {"kata": {"enabled": False}}},
            "svc-broker": {"services": {"broker": {"agents": {"pods": {"grace": 1}}}}},
            "web-app-host": {"services": {"app": {"agents": ["claude"]}}},
            "web-app-plain": {"services": {"app": {}}},
            "web-app-bare": {},
        }
        self.assertEqual(
            ["svc-broker", "web-app-agent"],
            roles.sandboxed_roles(applications, applications),
        )


if __name__ == "__main__":
    unittest.main()
