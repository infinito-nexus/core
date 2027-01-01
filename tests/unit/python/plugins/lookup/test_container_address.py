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
from typing import Any

from ansible.errors import AnsibleError

from plugins.lookup.container_address import LookupModule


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
    **lookup_kwargs: Any,
) -> list[str]:
    apps = applications if applications is not None else _apps()
    with mock.patch("plugins.lookup.container_address.lookup_loader") as loader_mock:
        loader_mock.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [apps])
        lm = LookupModule()
        lm._loader = mock.MagicMock()
        return lm.run(
            [application_id, service_key], variables=variables or {}, **lookup_kwargs
        )


def _redis_apps() -> dict[str, Any]:
    return {
        "svc-db-redis": {
            "services": {
                "redis": {"name": "redis-central"},
                "sentinel": {"cpus": "0.1"},
            },
        },
    }


_HA_INSTANCE = {"host": "mgr-02", "host_id": "mgr-02", "service": "redis-mgr-02"}


class TestContainerExecAddrLookup(unittest.TestCase):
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

    def test_swarm_mode_names_the_ha_instance(self):
        out = _run(
            "svc-db-redis",
            "redis",
            variables={"DEPLOYMENT_MODE": "swarm"},
            applications=_redis_apps(),
            instance=_HA_INSTANCE,
        )
        self.assertEqual(out, ['"$(/usr/bin/resolve-container-id redis redis-mgr-02)"'])

    def test_swarm_mode_names_the_instance_sidecar_without_a_name(self):
        out = _run(
            "svc-db-redis",
            "sentinel",
            variables={"DEPLOYMENT_MODE": "swarm"},
            applications=_redis_apps(),
            instance=_HA_INSTANCE,
        )
        self.assertEqual(
            out, ['"$(/usr/bin/resolve-container-id redis redis-sentinel-mgr-02)"']
        )

    def test_sidecar_of_a_standalone_instance_raises(self):
        with self.assertRaises(AnsibleError):
            _run(
                "svc-db-redis",
                "sentinel",
                variables={"DEPLOYMENT_MODE": "swarm"},
                applications=_redis_apps(),
                instance={"host": "mgr-01", "host_id": None, "service": "redis"},
            )

    def test_compose_mode_ignores_the_instance(self):
        out = _run(
            "svc-db-redis",
            "redis",
            variables={"DEPLOYMENT_MODE": "compose"},
            applications=_redis_apps(),
            instance={"host": "mgr-01", "host_id": None, "service": "redis"},
        )
        self.assertEqual(out, ["redis-central"])


class TestKubernetesTarget(unittest.TestCase):
    def _address(self, application_id, service_key, *, scope=None, **kwargs) -> str:
        variables = {
            "DEPLOYMENT_MODE": "kubernetes",
            "application_id": scope or application_id,
            **kwargs.pop("variables", {}),
        }
        return _run(application_id, service_key, variables=variables, **kwargs)[0]

    def test_names_the_pod_by_role_and_service_key(self):
        self.assertEqual(
            self._address(
                "web-app-mattermost",
                "mattermost",
                applications=_apps(service_name="custom-mm-name"),
            ),
            "web-app-mattermost/mattermost",
        )

    def test_names_a_service_as_its_workload_is_named(self):
        apps = {"web-app-x": {"services": {"Data_Base": {"name": "x-db"}}}}
        self.assertEqual(
            self._address("web-app-x", "Data_Base", applications=apps),
            "web-app-x/data-base",
        )

    def test_the_word_application_stands_for_the_entity(self):
        self.assertEqual(
            self._address("web-app-mattermost", "application"),
            "web-app-mattermost/mattermost",
        )

    def test_names_the_ha_instance(self):
        self.assertEqual(
            self._address(
                "svc-db-redis",
                "redis",
                applications=_redis_apps(),
                instance=_HA_INSTANCE,
            ),
            "svc-db-redis/redis-mgr-02",
        )

    def test_another_role_is_reached_from_a_role_that_forces_compose(self):
        self.assertEqual(
            self._address(
                "web-app-mattermost",
                "mattermost",
                scope="web-app-matrix",
                variables={"compose_mode_force": "compose"},
            ),
            "web-app-mattermost/mattermost",
        )

    def test_a_role_that_forces_compose_keeps_its_own_container(self):
        self.assertEqual(
            self._address(
                "web-app-mattermost",
                "mattermost",
                variables={"compose_mode_force": "compose"},
            ),
            "mattermost",
        )

    def test_an_unknown_service_raises(self):
        with self.assertRaises(AnsibleError):
            self._address("web-app-mattermost", "missing")

    def test_an_unknown_role_raises(self):
        with self.assertRaises(AnsibleError):
            self._address("web-app-missing", "missing")


if __name__ == "__main__":
    unittest.main()
