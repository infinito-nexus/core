from __future__ import annotations

import ipaddress
import unittest
from importlib.util import module_from_spec, spec_from_file_location

from . import PROJECT_ROOT
from ._semaphore_fake import load_project

VECTORS = (
    (
        "wiki",
        "0b6f1c2e-3d4a-4b5c-8d6e-7f8091a2b3c4",
        "ws.example.org",
        "wiki.ws-0b6f1c2e-3d4a-4b5c-8d6e-7f8091a2b3c4.ws.example.org",
    ),
    (
        "a",
        "0a1b2c3d-0000-4000-8000-00000000000a",
        "example.com",
        "a.ws-0a1b2c3d-0000-4000-8000-00000000000a.example.com",
    ),
    (
        "shop-1",
        "ffffffff-ffff-4fff-bfff-ffffffffffff",
        "zone.platform.example.net",
        "shop-1.ws-ffffffff-ffff-4fff-bfff-ffffffffffff.zone.platform.example.net",
    ),
)


DOCUMENTATION = [ipaddress.ip_network("203.0.113.0/24")]


def public(_name):
    return ["203.0.113.10"]


def _monitoring():
    spec = spec_from_file_location(
        "monitoring_domain",
        PROJECT_ROOT / "roles/web-app-semaphore/files/python/monitoring.py",
    )
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DeployDomainTests(unittest.TestCase):
    def test_every_template_that_reads_the_domain_asks_the_store_for_the_label(self):
        project = load_project()
        surveys = {
            entry["name"]: dict(entry["survey"])
            for entry in (*project.WORKSPACE_TEMPLATES, *project.WORKSPACES_TEMPLATES)
        }
        self.assertEqual(
            {
                name: surveys[name].get("DNS_LABEL")
                for name in ("deploy", "update", "release", "monitoring")
            },
            {"deploy": True, "update": False, "release": None, "monitoring": False},
        )
        self.assertEqual(
            [
                name
                for name, survey in surveys.items()
                if "WORKSPACE_DNS_ZONE" in survey
            ],
            [],
        )

    def test_monitoring_federates_on_the_deploy_domain_only(self):
        monitoring = _monitoring()
        for _, workspace, _, domain in VECTORS:
            variables = {
                "ansible_host": "203.0.113.10",
                "DOMAIN_PRIMARY": "evil.example.net",
                "platform_monitoring": {"agent": False},
            }
            with self.subTest(domain=domain):
                entry = monitoring.plan(
                    workspace,
                    "apply",
                    "target",
                    {"_meta": {"hostvars": {"target": variables}}},
                    DOCUMENTATION,
                    domain,
                    public,
                )["entry"]
                self.assertEqual(entry["federation"], f"prometheus.{domain}")
                self.assertNotIn("evil.example.net", entry["domains"])
                self.assertIn(domain, entry["domains"])

    def test_negative_control_monitoring_refuses_a_malformed_deploy_domain(self):
        monitoring = _monitoring()
        variables = {"ansible_host": "203.0.113.10", "DOMAIN_PRIMARY": "ok.example.org"}
        for primary in ("", "Wiki.example.org", "x"):
            with (
                self.subTest(primary=primary),
                self.assertRaises(monitoring.RefusalError),
            ):
                monitoring.plan(
                    VECTORS[0][1],
                    "apply",
                    "target",
                    {"_meta": {"hostvars": {"target": variables}}},
                    DOCUMENTATION,
                    primary,
                    public,
                )


if __name__ == "__main__":
    unittest.main()
