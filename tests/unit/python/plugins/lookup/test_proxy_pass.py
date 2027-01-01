# covers: ansible.cfg meta/categories.yml roles/**
"""Tests for the proxy_pass lookup wiring (DEPLOYMENT_MODE + overrides)."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from typing import Any

from ansible.errors import AnsibleError

from plugins.lookup.proxy_pass import LookupModule
from utils.roles.pod import in_pods


class _Templar:
    def __init__(self, vars_=None):
        self.available_variables = vars_ or {}

    def template(self, value, **_):
        return value


def _apps() -> dict[str, Any]:
    return {
        "web-app-baserow": {
            "services": {
                "baserow": {
                    "ports": {"local": {"http": 8017}, "internal": {"http": 80}},
                },
            },
        },
        "web-svc-logout": {
            "services": {
                "logout": {
                    "ports": {"local": {"http": 8048}, "internal": {"http": 8000}},
                },
            },
        },
    }


def _run(terms, *, variables, **kwargs):
    lm = LookupModule()
    lm._templar = _Templar(variables)
    lm._loader = mock.MagicMock()
    with mock.patch("plugins.lookup.proxy_pass.lookup_loader") as loader_mock:
        loader_mock.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [_apps()])
        return lm.run(terms, variables=variables, **kwargs)


class TestProxyPassLookup(unittest.TestCase):
    def test_missing_application_id_raises(self):
        with self.assertRaises(AnsibleError):
            _run([], variables={"DEPLOYMENT_MODE": "swarm"})

    def test_swarm_app_directive_defaults_service_key_to_entity(self):
        out = _run(
            ["web-app-baserow"],
            variables={"DEPLOYMENT_MODE": "swarm"},
            tail="request",
        )
        self.assertEqual(
            out[0],
            'set $proxy_pass_upstream "baserow:80";\n'
            "    proxy_pass http://$proxy_pass_upstream$request_uri;",
        )

    def test_compose_app_directive(self):
        out = _run(
            ["web-app-baserow", "application", "http"],
            variables={"DEPLOYMENT_MODE": "compose"},
            tail="request",
        )
        self.assertEqual(out[0], "proxy_pass http://127.0.0.1:8017;")

    def test_oauth2_internal_port_override_swarm(self):
        out = _run(
            ["web-app-baserow", "sso-proxy", "http"],
            variables={"DEPLOYMENT_MODE": "swarm"},
            tail="oauth2",
            internal_port=4180,
        )
        self.assertEqual(
            out[0],
            'set $proxy_pass_upstream "baserow_sso-proxy:4180";\n'
            "    proxy_pass http://$proxy_pass_upstream$uri$is_args$args;",
        )

    def test_swarm_force_bridge_bool_uses_host_gateway_literal(self):
        apps = {
            "web-app-matrix": {
                "services": {
                    "matrix": {"ports": {"local": {"http": 8021}}},
                },
                "networks": {"local": {"force_bridge": True}},
            }
        }
        lm = LookupModule()
        lm._templar = _Templar({"DEPLOYMENT_MODE": "swarm"})
        lm._loader = mock.MagicMock()
        with mock.patch("plugins.lookup.proxy_pass.lookup_loader") as loader_mock:
            loader_mock.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [apps])
            out = lm.run(
                ["web-app-matrix", "matrix", "http"],
                variables={"DEPLOYMENT_MODE": "swarm"},
            )
        self.assertEqual(out[0], "proxy_pass http://host.docker.internal:8021;")

    def test_swarm_force_bridge_template_string_is_resolved(self):
        apps = {
            "web-app-matrix": {
                "services": {"matrix": {"ports": {"local": {"http": 8021}}}},
                "networks": {"local": {"force_bridge": "{{ flavor_is_ansible }}"}},
            }
        }

        class _ResolvingTemplar(_Templar):
            def template(self, value, **_):
                return True if value == "{{ flavor_is_ansible }}" else value

        lm = LookupModule()
        lm._templar = _ResolvingTemplar({"DEPLOYMENT_MODE": "swarm"})
        lm._loader = mock.MagicMock()
        with mock.patch("plugins.lookup.proxy_pass.lookup_loader") as loader_mock:
            loader_mock.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [apps])
            out = lm.run(
                ["web-app-matrix", "matrix", "http"],
                variables={"DEPLOYMENT_MODE": "swarm"},
            )
        self.assertEqual(out[0], "proxy_pass http://host.docker.internal:8021;")

    def test_unresolved_force_bridge_template_hard_fails(self):
        apps = {
            "web-app-matrix": {
                "services": {"matrix": {"ports": {"local": {"http": 8021}}}},
                "networks": {"local": {"force_bridge": "{{ never_resolves }}"}},
            }
        }
        lm = LookupModule()
        lm._templar = _Templar({"DEPLOYMENT_MODE": "swarm"})
        lm._loader = mock.MagicMock()
        with (
            mock.patch("plugins.lookup.proxy_pass.lookup_loader") as loader_mock,
            self.assertRaises(AnsibleError),
        ):
            loader_mock.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [apps])
            lm.run(
                ["web-app-matrix", "matrix", "http"],
                variables={"DEPLOYMENT_MODE": "swarm"},
            )

    def test_force_bridge_host_gateway_survives_compose_mode_force(self):
        apps = {
            "web-app-matrix": {
                "services": {"matrix": {"ports": {"local": {"http": 8021}}}},
                "networks": {"local": {"force_bridge": True}},
            }
        }
        lm = LookupModule()
        lm._templar = _Templar(
            {"DEPLOYMENT_MODE": "swarm", "compose_mode_force": "compose"}
        )
        lm._loader = mock.MagicMock()
        with mock.patch("plugins.lookup.proxy_pass.lookup_loader") as loader_mock:
            loader_mock.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [apps])
            out = lm.run(
                ["web-app-matrix", "matrix", "http"],
                variables={
                    "DEPLOYMENT_MODE": "swarm",
                    "IS_COMPOSE_MODE": False,
                    "IS_SWARM_MODE": True,
                    "compose_mode_force": "compose",
                },
            )
        self.assertEqual(out[0], "proxy_pass http://host.docker.internal:8021;")

    def test_force_bridge_compose_real_mode_stays_loopback(self):
        apps = {
            "web-app-matrix": {
                "services": {"matrix": {"ports": {"local": {"http": 8021}}}},
                "networks": {"local": {"force_bridge": True}},
            }
        }
        lm = LookupModule()
        lm._templar = _Templar(
            {"DEPLOYMENT_MODE": "compose", "compose_mode_force": "compose"}
        )
        lm._loader = mock.MagicMock()
        with mock.patch("plugins.lookup.proxy_pass.lookup_loader") as loader_mock:
            loader_mock.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [apps])
            out = lm.run(
                ["web-app-matrix", "matrix", "http"],
                variables={
                    "DEPLOYMENT_MODE": "compose",
                    "IS_COMPOSE_MODE": True,
                    "IS_SWARM_MODE": False,
                    "compose_mode_force": "compose",
                },
            )
        self.assertEqual(out[0], "proxy_pass http://127.0.0.1:8021;")

    def test_a_forced_scope_leaves_a_foreign_app_at_the_cluster_mode(self):
        out = _run(
            ["web-svc-logout", "logout", "http"],
            variables={
                "DEPLOYMENT_MODE": "swarm",
                "compose_mode_force": "compose",
                "application_id": "web-app-baserow",
            },
            tail="/logout",
        )
        self.assertEqual(
            out[0],
            'set $proxy_pass_upstream "logout:8000";\n'
            "    proxy_pass http://$proxy_pass_upstream/logout;",
        )

    def test_kubernetes_names_the_service_in_full(self):
        out = _run(
            ["web-app-baserow"],
            variables={
                "DEPLOYMENT_MODE": "kubernetes",
                "NETWORK_KUBERNETES_DOMAIN": "k8s.example",
            },
        )
        self.assertEqual(
            out[0],
            'set $proxy_pass_upstream "baserow.web-app-baserow.svc.k8s.example:80";\n'
            "    proxy_pass http://$proxy_pass_upstream$request_uri;",
        )

    def test_kubernetes_refuses_an_app_forced_to_compose(self):
        with self.assertRaisesRegex(AnsibleError, "forces compose"):
            _run(
                ["web-app-baserow"],
                variables={
                    "DEPLOYMENT_MODE": "kubernetes",
                    "compose_mode_force": "compose",
                    "application_id": "web-app-baserow",
                },
            )

    def test_kubernetes_agrees_with_the_lookups_that_name_a_pod(self):
        for scope in ("", "web-app-baserow", "web-svc-logout"):
            for forced in ("", "compose", "kubernetes"):
                variables = {
                    "DEPLOYMENT_MODE": "kubernetes",
                    "NETWORK_KUBERNETES_DOMAIN": "cluster.local",
                    "compose_mode_force": forced,
                    "application_id": scope,
                }
                with self.subTest(scope=scope, forced=forced):
                    try:
                        named = (
                            ".svc." in _run(["web-app-baserow"], variables=variables)[0]
                        )
                    except AnsibleError:
                        named = False
                    self.assertEqual(in_pods(variables, None, "web-app-baserow"), named)

    def test_a_forced_scope_still_forces_its_own_app(self):
        out = _run(
            ["web-app-baserow", "application", "http"],
            variables={
                "DEPLOYMENT_MODE": "swarm",
                "compose_mode_force": "compose",
                "application_id": "web-app-baserow",
            },
            tail="request",
        )
        self.assertEqual(out[0], "proxy_pass http://127.0.0.1:8017;")

    def test_resolution_error_becomes_ansible_error(self):
        lm = LookupModule()
        lm._templar = _Templar({"DEPLOYMENT_MODE": "swarm"})
        lm._loader = mock.MagicMock()
        with (
            mock.patch("plugins.lookup.proxy_pass.lookup_loader") as loader_mock,
            self.assertRaises(AnsibleError),
        ):
            loader_mock.get.return_value = mock.MagicMock(
                run=lambda *_a, **_k: [
                    {"web-app-x": {"services": {"x": {"ports": {"local": {}}}}}}
                ]
            )
            lm.run(
                ["web-app-x", "application", "http"],
                variables={"DEPLOYMENT_MODE": "swarm"},
            )


def _stream_apps() -> dict[str, Any]:
    return {
        "svc-db-openldap": {
            "services": {
                "openldap": {
                    "ports": {"local": {"ldap": 389}, "internal": {"ldap": 389}},
                },
            },
        },
    }


def _run_stream(mode, **kwargs):
    lm = LookupModule()
    lm._templar = _Templar({"DEPLOYMENT_MODE": mode})
    lm._loader = mock.MagicMock()
    with mock.patch("plugins.lookup.proxy_pass.lookup_loader") as loader_mock:
        loader_mock.get.return_value = mock.MagicMock(
            run=lambda *_a, **_k: [_stream_apps()]
        )
        return lm.run(
            ["svc-db-openldap", "openldap", "ldap"],
            variables={"DEPLOYMENT_MODE": mode},
            **kwargs,
        )[0]


class TestProxyPassStream(unittest.TestCase):
    def test_swarm_stream_resolves_the_service_per_connection(self):
        self.assertEqual(
            _run_stream("swarm", stream=True),
            'set $proxy_pass_upstream "openldap:389";\n'
            "    proxy_pass $proxy_pass_upstream;",
        )

    def test_compose_stream_reaches_the_published_loopback_port(self):
        self.assertEqual(
            _run_stream("compose", stream=True), "proxy_pass 127.0.0.1:389;"
        )

    def test_without_stream_the_same_upstream_renders_the_http_form(self):
        self.assertEqual(_run_stream("compose"), "proxy_pass http://127.0.0.1:389;")

    def test_stream_refuses_the_http_tail(self):
        with self.assertRaises(AnsibleError):
            _run_stream("swarm", stream=True, tail="/")


if __name__ == "__main__":
    unittest.main()
