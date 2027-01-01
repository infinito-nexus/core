# covers: ansible.cfg meta/categories.yml roles/web-app-matomo/vars/main.yml roles/web-app-mattermost/vars/main.yml
"""Unit tests for the container_service lookup plugin.

Pins the SPOT contract: bare service name in compose mode, swarm
service name in `<stack>_<service_key>` form in swarm mode.
"""

from __future__ import annotations

import unittest
import unittest.mock as mock
from typing import Any

from ansible.errors import AnsibleError

from plugins.lookup.container_service import LookupModule


def _apps(service_name: str = "mattermost") -> dict[str, Any]:
    return {
        "web-app-mattermost": {
            "services": {
                "mattermost": {"name": service_name},
            },
        },
    }


def _run(
    application_id: str,
    service_key: str,
    *,
    variables: dict[str, Any] | None = None,
    applications: dict[str, Any] | None = None,
) -> list[str]:
    apps = applications if applications is not None else _apps()
    lm = LookupModule()
    lm._loader = mock.MagicMock()
    with mock.patch("plugins.lookup.container_service.lookup_loader") as loader_mock:
        loader_mock.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [apps])
        return lm.run([application_id, service_key], variables=variables or {})


class TestContainerServiceLookup(unittest.TestCase):
    def test_kubernetes_mode_names_the_host_of_the_service(self):
        out = _run(
            "web-app-mattermost",
            "mattermost",
            variables={"DEPLOYMENT_MODE": "kubernetes"},
            applications=_apps(service_name="custom-mm-name"),
        )
        self.assertEqual(out, ["mattermost.web-app-mattermost.svc"])

    def test_a_role_that_forces_compose_keeps_only_its_own_container(self):
        for scope, wanted in (
            ("web-app-mattermost", "mattermost"),
            ("web-app-matrix", "mattermost.web-app-mattermost.svc"),
        ):
            with self.subTest(scope):
                variables = {
                    "DEPLOYMENT_MODE": "kubernetes",
                    "compose_mode_force": "compose",
                    "application_id": scope,
                }
                out = _run("web-app-mattermost", "mattermost", variables=variables)
                self.assertEqual(out, [wanted])

    def test_kubernetes_mode_refuses_a_name_without_a_dns_label(self):
        with self.assertRaises(AnsibleError):
            _run(
                "web-app-x",
                "___",
                variables={"DEPLOYMENT_MODE": "kubernetes"},
                applications={"web-app-x": {"services": {"___": {"name": "x"}}}},
            )

    def test_swarm_mode_returns_stack_service_name(self):
        out = _run(
            "web-app-mattermost",
            "mattermost",
            variables={"DEPLOYMENT_MODE": "swarm"},
        )
        self.assertEqual(out, ["mattermost_mattermost"])

    def test_swarm_mode_ignores_services_name_field(self):
        apps = _apps(service_name="custom-mm-name")
        out = _run(
            "web-app-mattermost",
            "mattermost",
            variables={"DEPLOYMENT_MODE": "swarm"},
            applications=apps,
        )
        self.assertEqual(out, ["mattermost_mattermost"])

    def test_swarm_mode_distinguishes_bootstrap_service_key(self):
        apps = {
            "web-app-matomo": {
                "services": {
                    "matomo": {"name": "matomo"},
                    "bootstrap": {"name": "matomo-bootstrap"},
                },
            },
        }
        out = _run(
            "web-app-matomo",
            "bootstrap",
            variables={"DEPLOYMENT_MODE": "swarm"},
            applications=apps,
        )
        self.assertEqual(out, ["matomo_bootstrap"])

    def test_application_with_no_services_raises(self):
        apps = {"web-app-mattermost": {}}
        with self.assertRaises(AnsibleError):
            _run(
                "web-app-mattermost",
                "mattermost",
                variables={"DEPLOYMENT_MODE": "swarm"},
                applications=apps,
            )


if __name__ == "__main__":
    unittest.main()
