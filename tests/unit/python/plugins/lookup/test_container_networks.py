# covers: ansible.cfg meta/categories.yml meta/distros.yml plugins/filter/merge/__init__.py plugins/filter/merge/with_defaults.py plugins/lookup/** roles/** utils/cache/addons.py utils/cache/applications.py utils/cache/carrier.py utils/cache/domains.py utils/cache/reset.py utils/cache/role_config.py utils/cache/schema_credentials.py utils/cache/tokens.py utils/cache/users/__init__.py utils/cache/users/accounts.py utils/cache/users/email_policy.py utils/cache/users/forwards.py utils/cache/users/placeholders.py utils/cache/users/reservations.py utils/cache/users/scope.py utils/cache/variants.py utils/domains/__init__.py utils/domains/application_domain_index.py utils/mail/__init__.py utils/mail/policy.py utils/mail/provider.py utils/manager/credential_key.py utils/roles/applications/mcp.py utils/roles/applications/services/database.py
"""Unit tests for plugins/lookup/container_networks.py.

Mocks the Ansible-side machinery and asserts that the plugin glue
resolves variables and chains the underlying ``render_container_networks``
function correctly. Rendering correctness itself is covered by
tests.unit.utils.networks.test_render and the integration snapshot test.
"""

from __future__ import annotations

import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError

from plugins.lookup.container_networks import LookupModule


class _Templar:
    def __init__(self, vars_=None):
        self.available_variables = vars_ or {}

    def template(self, value, **_):
        return value


def _make_lookup(vars_=None):
    lm = LookupModule()
    lm._templar = _Templar(vars_ or {})
    lm._loader = mock.MagicMock()
    return lm


class TestContainerNetworksLookup(unittest.TestCase):
    def test_raises_when_more_than_one_term_supplied(self):
        lm = _make_lookup({"application_id": "x", "DEPLOYMENT_MODE": "swarm"})
        with self.assertRaises(AnsibleError):
            lm.run(["relay", "unexpected"], variables=lm._templar.available_variables)

    def test_raises_when_application_id_missing(self):
        lm = _make_lookup({"DEPLOYMENT_MODE": "swarm"})
        with self.assertRaises(AnsibleError):
            lm.run([], variables={})

    def test_chains_render_with_resolved_vars(self):
        vars_ = {
            "application_id": "web-app-baserow",
            "DEPLOYMENT_MODE": "compose",
            "IS_COMPOSE_MODE": True,
            "IS_SWARM_MODE": False,
        }
        lm = _make_lookup(vars_)

        with (
            mock.patch(
                "utils.networks.lookup_context.build_service_registry_from_applications",
                return_value={},
            ),
            mock.patch("utils.networks.lookup_context.lookup_loader") as loader_mock,
            mock.patch(
                "plugins.lookup.container_networks.render_container_networks",
                return_value="RENDERED",
            ) as render_mock,
        ):
            loader_mock.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [{}])

            result = lm.run([], variables=vars_)

        self.assertEqual(result, ["RENDERED"])
        kwargs = render_mock.call_args.kwargs
        self.assertEqual(kwargs["application_id"], "web-app-baserow")
        self.assertEqual(kwargs["deployment_mode"], "compose")
        self.assertFalse(kwargs["reverse_proxy"])

    def test_passes_reverse_proxy_through(self):
        vars_ = {"application_id": "web-svc-loki", "DEPLOYMENT_MODE": "swarm"}
        lm = _make_lookup(vars_)

        with (
            mock.patch(
                "utils.networks.lookup_context.build_service_registry_from_applications",
                return_value={},
            ),
            mock.patch("utils.networks.lookup_context.lookup_loader") as loader_mock,
            mock.patch(
                "plugins.lookup.container_networks.render_container_networks",
                return_value="RENDERED",
            ) as render_mock,
        ):
            loader_mock.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [{}])

            lm.run([], variables=vars_, own_network_only=True, reverse_proxy=True)

        self.assertTrue(render_mock.call_args.kwargs["reverse_proxy"])

    def _run_with_engine_overlay_aliases(self, value):
        vars_ = {"application_id": "svc-db-mariadb", "DEPLOYMENT_MODE": "swarm"}
        lm = _make_lookup(vars_)

        with (
            mock.patch(
                "utils.networks.lookup_context.build_service_registry_from_applications",
                return_value={},
            ),
            mock.patch("utils.networks.lookup_context.lookup_loader") as loader_mock,
            mock.patch(
                "plugins.lookup.container_networks.render_container_networks",
                return_value="RENDERED",
            ) as render_mock,
        ):
            loader_mock.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [{}])
            lm.run(
                [],
                variables=vars_,
                engine_overlay=True,
                engine_overlay_aliases=value,
            )
        return render_mock

    def test_passes_engine_overlay_aliases_through(self):
        render_mock = self._run_with_engine_overlay_aliases(["peer-mariadb-node1"])

        self.assertEqual(
            render_mock.call_args.kwargs["engine_overlay_aliases"],
            ["peer-mariadb-node1"],
        )

    def test_rejects_engine_overlay_aliases_that_are_not_a_list_of_strings(self):
        with self.assertRaises(AnsibleError):
            self._run_with_engine_overlay_aliases("peer-mariadb-node1")
        with self.assertRaises(AnsibleError):
            self._run_with_engine_overlay_aliases([""])

    def _run_with_configured_aliases(self, configured, render_mock=None):
        vars_ = {"application_id": "web-app-x", "DEPLOYMENT_MODE": "compose"}
        lm = _make_lookup(vars_)
        config_calls: list[tuple] = []

        def _config_run(args, **_):
            config_calls.append(tuple(args))
            return [configured]

        def _get(name, **_):
            if name == "config":
                return mock.MagicMock(run=_config_run)
            return mock.MagicMock(run=lambda *_a, **_k: [{}])

        with (
            mock.patch(
                "utils.networks.lookup_context.build_service_registry_from_applications",
                return_value={},
            ),
            mock.patch("utils.networks.lookup_context.lookup_loader") as loader_mock,
            mock.patch(
                "plugins.lookup.container_networks.render_container_networks",
                render_mock or mock.MagicMock(return_value="RENDERED"),
            ),
        ):
            loader_mock.get.side_effect = _get
            lm.run(["relay"], variables=vars_)
        return config_calls

    def test_reads_the_service_network_aliases_from_its_config(self):
        render_mock = mock.MagicMock(return_value="RENDERED")
        config_calls = self._run_with_configured_aliases(["a.example.com"], render_mock)

        self.assertIn(
            ("web-app-x", "services.relay.network_aliases", None), config_calls
        )
        self.assertEqual(render_mock.call_args.kwargs["aliases"], ["a.example.com"])

    def test_without_a_service_no_aliases_are_read(self):
        vars_ = {"application_id": "web-app-x", "DEPLOYMENT_MODE": "compose"}
        lm = _make_lookup(vars_)

        with (
            mock.patch(
                "utils.networks.lookup_context.build_service_registry_from_applications",
                return_value={},
            ),
            mock.patch("utils.networks.lookup_context.lookup_loader") as loader_mock,
            mock.patch(
                "plugins.lookup.container_networks.render_container_networks",
                return_value="RENDERED",
            ) as render_mock,
        ):
            loader_mock.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [{}])
            lm.run([], variables=vars_)

        self.assertIsNone(render_mock.call_args.kwargs["aliases"])

    def test_rejects_network_aliases_that_are_not_a_list_of_strings(self):
        with self.assertRaises(AnsibleError):
            self._run_with_configured_aliases("a.example.com")

    def test_rejects_a_service_without_network_aliases(self):
        with self.assertRaises(AnsibleError):
            self._run_with_configured_aliases(None)

    def test_falls_back_to_compose_when_deployment_mode_unset(self):
        vars_ = {"application_id": "web-app-x"}
        lm = _make_lookup(vars_)

        with (
            mock.patch(
                "utils.networks.lookup_context.build_service_registry_from_applications",
                return_value={},
            ),
            mock.patch("utils.networks.lookup_context.lookup_loader") as loader_mock,
            mock.patch(
                "plugins.lookup.container_networks.render_container_networks",
                return_value="RENDERED",
            ) as render_mock,
        ):
            loader_mock.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [{}])
            lm.run([], variables=vars_)

        self.assertEqual(render_mock.call_args.kwargs["deployment_mode"], "compose")

    def test_lookup_closures_pass_arguments_in_expected_order(self):
        """config_lookup.run([app, path, default]) and
        database_lookup.run([app, key]), both with variables=vars_."""
        vars_ = {
            "application_id": "web-app-x",
            "DEPLOYMENT_MODE": "swarm",
            "IS_COMPOSE_MODE": False,
            "IS_SWARM_MODE": True,
        }
        lm = _make_lookup(vars_)

        config_calls: list[tuple] = []
        database_calls: list[tuple] = []

        def _config_run(args, **kwargs):
            config_calls.append((tuple(args), kwargs))
            return [args[2] if len(args) > 2 else None]

        def _database_run(args, **kwargs):
            database_calls.append((tuple(args), kwargs))
            return [""]

        def _exercise(*_, lookup_config, lookup_database, **__):
            lookup_config("web-app-x", "services.ldap.enabled", False)
            lookup_database("web-app-x", "shared")
            return "RENDERED"

        with (
            mock.patch(
                "utils.networks.lookup_context.build_service_registry_from_applications",
                return_value={},
            ),
            mock.patch("utils.networks.lookup_context.lookup_loader") as loader_mock,
            mock.patch(
                "plugins.lookup.container_networks.render_container_networks",
                side_effect=_exercise,
            ),
        ):

            def _get(name, **_):
                if name == "applications":
                    return mock.MagicMock(run=lambda *_a, **_k: [{}])
                if name == "config":
                    return mock.MagicMock(run=_config_run)
                return mock.MagicMock(run=_database_run)

            loader_mock.get.side_effect = _get
            lm.run([], variables=vars_)

        self.assertEqual(len(config_calls), 1)
        args, kwargs = config_calls[0]
        self.assertEqual(args, ("web-app-x", "services.ldap.enabled", False))
        self.assertEqual(kwargs.get("variables"), vars_)

        self.assertEqual(len(database_calls), 1)
        args, kwargs = database_calls[0]
        self.assertEqual(args, ("web-app-x", "shared"))
        self.assertEqual(kwargs.get("variables"), vars_)


if __name__ == "__main__":
    unittest.main()
