# covers: roles/web-app-hermes/** roles/web-app-openclaw/** roles/web-app-workspace/** roles/sys-svc-compose/templates/** roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**
from __future__ import annotations

import copy
import unittest
import unittest.mock

from utils.cache.yaml import load_yaml_str
from utils.modes import COMPOSE, KUBERNETES
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

from . import _render
from ._translate import SANDBOX

SERVICES = {
    "web-app-hermes": "hermes",
    "web-app-openclaw": "openclaw",
    "web-app-workspace": "workspace",
}


class TestSandboxSwitch(unittest.TestCase):
    def runtime(self, role: str, mode: str, enabled: bool) -> str | None:
        """
        Args:
            role: the role id.
            mode: the deployment mode.
            enabled: what an inventory says about the sandbox of the role.

        Returns:
            The runtime the app asks for, None for the ordinary one.
        """
        applications = copy.deepcopy(_render._applications(0))
        applications[role]["services"]["kata"]["enabled"] = enabled
        with unittest.mock.patch.object(
            _render, "_applications", return_value=applications
        ):
            text = _render.templated(role, ROLE_FILE_TEMPL_COMPOSE, mode)
        return load_yaml_str(text)["services"][SERVICES[role]].get("runtime")

    def test_a_pod_asks_for_the_sandbox_whatever_the_switch_says(self) -> None:
        for role in SERVICES:
            for enabled in (True, False):
                with self.subTest(role=role, enabled=enabled):
                    self.assertEqual(SANDBOX, self.runtime(role, KUBERNETES, enabled))

    def test_the_switch_counts_in_compose(self) -> None:
        for role in SERVICES:
            with self.subTest(role):
                self.assertEqual(SANDBOX, self.runtime(role, COMPOSE, True))
                self.assertIsNone(self.runtime(role, COMPOSE, False))


if __name__ == "__main__":
    unittest.main()
