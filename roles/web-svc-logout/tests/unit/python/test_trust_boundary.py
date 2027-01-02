# covers: roles/web-svc-logout/** roles/web-svc-logout/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/web-app-keycloak/filter_plugins/oidc_clients.py roles/web-app-keycloak/meta/services.yml
from __future__ import annotations

import importlib.util
import re
import unittest

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

from plugins.filter.logout_domains import FilterModule as LogoutDomainsFilter
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

APP = "web-svc-logout"
ROLE = PROJECT_ROOT / "roles" / APP
KEYCLOAK = PROJECT_ROOT / "roles" / "web-app-keycloak"
VHOST_TEMPLATE = ROLE / "templates" / "proxy.conf.j2"
GATE_LOCATION = re.compile(r"(?ms)^location \^~ /backchannel/ \{(?P<body>.*?)^\}")


def _load_filter(path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OIDC_CLIENTS = _load_filter(
    KEYCLOAK / "filter_plugins" / "oidc_clients.py", "logout_oidc_clients"
)
LOGOUT_DOMAINS = LogoutDomainsFilter().filters()["logout_domains"]


def services(role) -> dict:
    return load_yaml_any(str(role / ROLE_FILE_META_SERVICES))


def rendered_gate_vhost() -> str:
    """
    Returns:
        The extra configuration the conductor's proxy template hands the
        generic vhost, rendered with stubbed lookups and includes.
    """
    stubs = {
        "roles/sys-svc-proxy/templates/vhost/basic.conf.j2": (
            "{{ webserver_extra_configuration }}"
        ),
        "roles/sys-svc-proxy/templates/headers/forwarded_base.conf.j2": "",
        "roles/sys-svc-proxy/templates/headers/identity_request_strips.conf.j2": "",
        "roles/sys-svc-proxy/templates/headers/upstream_strips.conf.j2": "",
    }
    answers = {
        "config": 8080,
        "asset": "/bootstrap.js",
        "proxy_pass": "proxy_pass http://127.0.0.1:8080;",
    }
    env = Environment(
        loader=ChoiceLoader([DictLoader(stubs), FileSystemLoader(str(PROJECT_ROOT))]),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["network_of"] = lambda _domain: "clearnet"
    env.filters["labelled"] = lambda value, _label, _separator: value
    env.globals["lookup"] = lambda name, *_terms, **_options: answers[name]
    return env.get_template(str(VHOST_TEMPLATE.relative_to(PROJECT_ROOT))).render(
        application_id=APP,
        domain="logout.example.test",
        front_proxy_domain="logout.example.test",
        LOGOUT_INSTANCES=[{"network": "clearnet", "label": ""}],
        LOGOUT_CONDUCTOR_BOOTSTRAP_UPSTREAM="/bootstrap-upstream.js",
        proxy_internal_port=80,
        group_names=[APP],
    )


class TestLogoutConductorOwnsNoKeycloakClient(unittest.TestCase):
    def test_keycloak_imports_no_client_of_the_role(self) -> None:
        applications = {APP: {"services": services(ROLE)}}
        self.assertEqual(OIDC_CLIENTS.kc_declared_client_apps(applications, [APP]), [])

    def test_a_declared_client_would_be_imported(self) -> None:
        applications = {
            APP: {"services": {"sso": {"oidc": {"clients": {"logout": APP}}}}}
        }
        self.assertEqual(
            OIDC_CLIENTS.kc_declared_client_apps(applications, [APP]), [APP]
        )


class TestLogoutConductorServesOnlyTheGateAsNewRoute(unittest.TestCase):
    def test_the_gate_admits_post_only(self) -> None:
        gate = GATE_LOCATION.search(rendered_gate_vhost())
        self.assertIsNotNone(gate)
        self.assertRegex(gate.group("body"), r"limit_except POST \{\s*deny all;\s*\}")


class TestLogoutConductorSweepsNoKeycloakOrigin(unittest.TestCase):
    def setUp(self) -> None:
        self.applications = {
            "web-app-keycloak": {
                "domains": {"canonical": ["auth.example.test"]},
                "services": services(KEYCLOAK),
            },
            "web-app-matrix": {
                "domains": {"canonical": ["matrix.example.test"]},
                "services": {"logout": {"enabled": True}},
            },
        }

    def test_the_sweep_never_targets_keycloak(self) -> None:
        self.assertEqual(
            LOGOUT_DOMAINS(self.applications, list(self.applications)),
            ["matrix.example.test"],
        )

    def test_keycloak_with_the_logout_service_on_would_be_swept(self) -> None:
        self.applications["web-app-keycloak"]["services"] = {
            "logout": {"enabled": True}
        }
        self.assertEqual(
            sorted(LOGOUT_DOMAINS(self.applications, list(self.applications))),
            ["auth.example.test", "matrix.example.test"],
        )


if __name__ == "__main__":
    unittest.main()
