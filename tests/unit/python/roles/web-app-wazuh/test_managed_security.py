from __future__ import annotations

import base64
import unittest
from importlib.util import module_from_spec, spec_from_file_location

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from plugins.lookup.bind_any import LookupModule as BindAny
from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_str

LEGACY = {"NETWORK_IP_FAMILIES": ["ipv4"], "NETWORK_ULA_PREFIX": ""}
ROLE = PROJECT_ROOT / "roles" / "web-app-wazuh"
TEMPLATES = ROLE / "templates"
FILTER = ROLE / "filter_plugins" / "wazuh_rendered.py"
RENDERED = ("roles_mapping.yml", "opensearch_dashboards.yml", "wazuh.yml")
SINKS = {
    "WAZUH_SECURITY": {
        "admin_group": "/roles/web-app-wazuh/administrator",
        "analyst_group": "/roles/web-app-wazuh/security-analyst",
        "readonly_group": "/roles/web-app-wazuh/readonly-auditor",
    },
    "WAZUH_DASHBOARD": {
        "default_route": "/app/home",
        "api_url": "https://wazuh.manager",
        "api_port": 55000,
        "api_username": "wazuh-wui",
    },
}


def _filter():
    spec = spec_from_file_location("wazuh_rendered", FILTER)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.wazuh_rendered


def _bind_any(name: str, *terms, **kwargs) -> str:
    if name != "bind_any":
        raise AssertionError(f"unexpected lookup({name!r}, {terms!r})")
    return ",".join(BindAny().run(list(terms), variables=LEGACY, **kwargs))


def _render(name: str) -> str:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    return env.get_template(f"{name}.j2").render(
        **SINKS,
        application_id="web-app-wazuh",
        lookup=_bind_any,
        WAZUH_RBAC_ADMIN_LDAP_CN="web-app-wazuh-administrator",
        WAZUH_RBAC_ANALYST_LDAP_CN="web-app-wazuh-security-analyst",
        WAZUH_RBAC_READONLY_LDAP_CN="web-app-wazuh-readonly-auditor",
        WAZUH_DASHBOARD_SERVICE_USERNAME="dashboard",
        WAZUH_DASHBOARD_INTERNAL_PORT=5601,
        WAZUH_INDEXER_URL="https://wazuh.indexer:9200",
        WAZUH_DESIGN_ENABLED=False,
        WAZUH_OIDC_ENABLED=False,
        WAZUH_API_HOST_ID="default",
        WAZUH_WUI_PASSWORD="unused",
    )


def _slurped() -> list[dict]:
    return [
        {"item": name, "content": base64.b64encode(_render(name).encode()).decode()}
        for name in RENDERED
    ]


class TestTheDriftReadsWhatTheTemplatesRender(unittest.TestCase):
    def test_each_form_reads_back_the_values_its_sink_rendered(self) -> None:
        self.assertEqual(
            {
                "security": SINKS["WAZUH_SECURITY"],
                "dashboard": SINKS["WAZUH_DASHBOARD"],
            },
            _filter()(_slurped()),
        )

    def test_a_form_whose_file_the_slurp_did_not_read_is_skipped(self) -> None:
        slurped = _slurped()
        slurped[2] = {"item": "wazuh.yml", "failed": True}
        held = _filter()(slurped)
        self.assertNotIn("dashboard", held)
        self.assertEqual(SINKS["WAZUH_SECURITY"], held["security"])


class TestOpenSearchLocksTheManagedSecurity(unittest.TestCase):
    def test_every_managed_role_mapping_is_reserved(self) -> None:
        mappings = load_yaml_str(_render("roles_mapping.yml"))
        mappings.pop("_meta")
        self.assertEqual({True}, {entry["reserved"] for entry in mappings.values()})


if __name__ == "__main__":
    unittest.main()
