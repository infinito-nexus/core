# covers: ansible.cfg meta/categories.yml roles/web-app-mattermost/vars/main.yml
"""Unit tests for the container_address lookup plugin.

Pins the SPOT contract: bare service name in compose mode, shell
subshell invoking the resolver helper in swarm mode. The subshell
form defers task → container ID resolution to the moment the shell
evaluates the command, eliminating the parse-time race that a
resolved-value lookup would introduce.
"""

from __future__ import annotations

import unittest
import unittest.mock as mock
from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleError

from plugins.lookup.container_address import LookupModule
from utils.cache.applications import LazyApplications

if TYPE_CHECKING:
    from collections.abc import Mapping


def _apps(service_name: str = "mattermost") -> dict[str, Any]:
    return {
        "web-app-mattermost": {
            "services": {
                "mattermost": {"name": service_name},
            },
        },
    }


class _LazyPayload(LazyApplications):
    """
    Args:
        render: answers the read of one application.
    """

    def __init__(self, render) -> None:
        self.render = render
        self.rendered: list[str] = []

    def __contains__(self, key) -> bool:
        return key in _apps()

    def __getitem__(self, key):
        self.rendered.append(key)
        return self.render(key)

    def __iter__(self):
        return iter(_apps())

    def __len__(self) -> int:
        return len(_apps())


def _run(
    application_id: str,
    service_key: str,
    *,
    variables: dict[str, Any] | None = None,
    applications: Mapping[str, Any] | None = None,
) -> list[str]:
    apps = applications if applications is not None else _apps()
    with mock.patch("plugins.lookup.container_address.lookup_loader") as loader_mock:
        loader_mock.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [apps])
        lm = LookupModule()
        lm._loader = mock.MagicMock()
        return lm.run([application_id, service_key], variables=variables or {})


class TestContainerExecAddrLookup(unittest.TestCase):
    def test_the_lazy_payload_is_asked_for_the_named_application_only(self):
        payload = _LazyPayload(_apps().__getitem__)
        applications = mock.MagicMock()
        applications.run.return_value = [payload]
        with mock.patch("plugins.lookup.container_address.lookup_loader") as loader:
            loader.get.return_value = applications
            out = LookupModule().run(["web-app-mattermost", "mattermost"], variables={})
        self.assertEqual(["mattermost"], out)
        applications.run.assert_called_once_with([], variables={}, lazy=True)
        self.assertEqual(["web-app-mattermost"], payload.rendered)

    def test_a_key_error_of_the_render_is_no_unknown_application(self):
        payload = _LazyPayload({}.__getitem__)
        with self.assertRaises(KeyError):
            _run("web-app-mattermost", "mattermost", applications=payload)

    def test_an_application_outside_the_payload_is_unknown(self):
        with self.assertRaisesRegex(AnsibleError, "unknown application_id"):
            _run("web-app-absent", "mattermost")

    def test_swarm_mode_emits_resolver_subshell(self):
        out = _run(
            "web-app-mattermost",
            "mattermost",
            variables={
                "DEPLOYMENT_MODE": "swarm",
                "IS_COMPOSE_MODE": False,
                "IS_SWARM_MODE": True,
                "BIN_RESOLVE_CONTAINER_ID": "/usr/bin/resolve-container-id",
            },
        )
        self.assertEqual(
            out,
            ['"$(/usr/bin/resolve-container-id mattermost mattermost)"'],
        )

    def test_swarm_mode_uses_default_resolver_path_when_missing(self):
        out = _run(
            "web-app-mattermost",
            "mattermost",
            variables={"DEPLOYMENT_MODE": "swarm"},
        )
        self.assertEqual(
            out,
            ['"$(/usr/bin/resolve-container-id mattermost mattermost)"'],
        )

    def test_swarm_mode_honours_overridden_resolver_path(self):
        out = _run(
            "web-app-mattermost",
            "mattermost",
            variables={
                "DEPLOYMENT_MODE": "swarm",
                "IS_COMPOSE_MODE": False,
                "IS_SWARM_MODE": True,
                "BIN_RESOLVE_CONTAINER_ID": "/opt/scripts/resolve-id",
            },
        )
        self.assertEqual(
            out,
            ['"$(/opt/scripts/resolve-id mattermost mattermost)"'],
        )

    def test_swarm_mode_uses_compose_yaml_service_key(self):
        apps = _apps(service_name="custom-mm-name")
        out = _run(
            "web-app-mattermost",
            "mattermost",
            variables={"DEPLOYMENT_MODE": "swarm"},
            applications=apps,
        )
        self.assertEqual(
            out,
            ['"$(/usr/bin/resolve-container-id mattermost mattermost)"'],
        )


if __name__ == "__main__":
    unittest.main()
