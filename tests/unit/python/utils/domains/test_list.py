# covers: ansible.cfg default.env utils/annotations/__init__.py utils/annotations/message.py utils/cache/base.py utils/cache/errors.py utils/domains/application_domain_index.py utils/domains/list.py utils/manager/__init__.py utils/manager/value_generator.py utils/paths.py utils/templating/__init__.py utils/templating/ansible.py utils/templating/expr.py
import importlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ansible.errors import AnsibleError

from plugins.filter.canonical_domains_map import FilterModule
from utils.cache.yaml import dump_yaml_str
from utils.domains.default_primary import default_domain_primary
from utils.roles.mapping import (
    ROLE_FILE_META_DOMAINS,
    ROLE_FILE_META_SERVER,
    ROLE_FILE_VARS_MAIN,
)
from utils.tls.common import iter_domains

domain_list = importlib.import_module("utils.domains.list")
DOMAIN = default_domain_primary()


class TestDomainList(unittest.TestCase):
    def write_role(self, roles_dir: Path, role_name: str, app_id: str, config: dict):
        role_dir = roles_dir / role_name
        (role_dir / "vars").mkdir(parents=True, exist_ok=True)
        (role_dir / "meta").mkdir(parents=True, exist_ok=True)
        (role_dir / ROLE_FILE_VARS_MAIN).write_text(
            dump_yaml_str({"application_id": app_id}),
            encoding="utf-8",
        )
        server_payload = (
            dict(config.get("server", {})) if isinstance(config, dict) else {}
        )
        domains_payload = server_payload.pop("domains", {})
        (role_dir / ROLE_FILE_META_SERVER).write_text(
            dump_yaml_str(server_payload),
            encoding="utf-8",
        )
        (role_dir / ROLE_FILE_META_DOMAINS).write_text(
            dump_yaml_str(domains_payload),
            encoding="utf-8",
        )

    def test_list_application_domains_renders_and_flattens_supported_shapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles_dir = Path(tmp) / "roles"
            roles_dir.mkdir()

            self.write_role(
                roles_dir,
                "web-app-dashboard",
                "web-app-dashboard",
                {
                    "server": {
                        "domains": {
                            "canonical": ["dashboard.{{ DOMAIN_PRIMARY }}"],
                            "aliases": ["www.dashboard.{{ DOMAIN_PRIMARY }}"],
                        }
                    }
                },
            )
            self.write_role(
                roles_dir,
                "web-app-fixture",
                "web-app-fixture",
                {
                    "server": {
                        "domains": {
                            "canonical": {
                                "api": "api.s3.{{ DOMAIN_PRIMARY }}",
                                "console": "console.s3.{{ DOMAIN_PRIMARY }}",
                            },
                            "aliases": [],
                        }
                    }
                },
            )

            with patch.object(domain_list, "ROLES_DIR", roles_dir):
                domains = domain_list.list_application_domains(DOMAIN)

            self.assertEqual(
                domains,
                sorted(
                    [
                        f"api.s3.{DOMAIN}",
                        f"console.s3.{DOMAIN}",
                        f"dashboard.{DOMAIN}",
                        f"test.{DOMAIN}",
                    ]
                ),
            )

    def test_list_application_domains_can_include_aliases_and_www_variants(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles_dir = Path(tmp) / "roles"
            roles_dir.mkdir()

            self.write_role(
                roles_dir,
                "web-app-dashboard",
                "web-app-dashboard",
                {
                    "server": {
                        "domains": {
                            "canonical": ["dashboard.{{ DOMAIN_PRIMARY }}"],
                            "aliases": ["www.dashboard.{{ DOMAIN_PRIMARY }}"],
                        }
                    }
                },
            )

            with patch.object(domain_list, "ROLES_DIR", roles_dir):
                domains = domain_list.list_application_domains(
                    DOMAIN,
                    include_aliases=True,
                    include_www=True,
                )

            self.assertEqual(
                domains,
                [
                    f"dashboard.{DOMAIN}",
                    f"test.{DOMAIN}",
                    f"www.dashboard.{DOMAIN}",
                    f"www.test.{DOMAIN}",
                ],
            )

    def test_list_application_domains_includes_derived_test_domain_without_roles(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles_dir = Path(tmp) / "roles"
            roles_dir.mkdir()

            with patch.object(domain_list, "ROLES_DIR", roles_dir):
                domains = domain_list.list_application_domains(DOMAIN)

            self.assertEqual(domains, [f"test.{DOMAIN}"])

    def test_every_domain_the_deploy_gives_a_role_is_listed(self):
        applications = {
            role.name: {
                "domains": domain_list.load_yaml_mapping(role / ROLE_FILE_META_DOMAINS)
            }
            for role in domain_list.ROLES_DIR.iterdir()
            if (role / ROLE_FILE_VARS_MAIN).exists()
            and domain_list.load_yaml_mapping(role / ROLE_FILE_VARS_MAIN).get(
                "application_id"
            )
            == role.name
        }
        deployed = FilterModule().canonical_domains_map(applications, DOMAIN)
        given = {
            domain for value in deployed.values() for domain in iter_domains(value)
        }
        self.assertIn(f"menu.{DOMAIN}", given)
        self.assertLessEqual(given, set(domain_list.list_application_domains(DOMAIN)))

    def test_a_web_role_that_declares_only_an_alias_keeps_its_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles_dir = Path(tmp) / "roles"
            self.write_role(
                roles_dir,
                "web-app-own",
                "web-app-own",
                {"server": {"domains": {"aliases": [f"old.{DOMAIN}"]}}},
            )
            with patch.object(domain_list, "ROLES_DIR", roles_dir):
                domains = domain_list.list_application_domains(DOMAIN)
        self.assertIn(f"own.{DOMAIN}", domains)

    def test_list_application_domains_raises_on_collisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles_dir = Path(tmp) / "roles"
            roles_dir.mkdir()

            shared_config = {
                "server": {
                    "domains": {
                        "canonical": ["same.{{ DOMAIN_PRIMARY }}"],
                        "aliases": [],
                    }
                }
            }
            self.write_role(roles_dir, "app-a", "app-a", shared_config)
            self.write_role(roles_dir, "app-b", "app-b", shared_config)

            with (
                patch.object(domain_list, "ROLES_DIR", roles_dir),
                self.assertRaises(AnsibleError),
            ):
                domain_list.list_application_domains(DOMAIN)


if __name__ == "__main__":
    unittest.main()
