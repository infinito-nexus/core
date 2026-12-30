# covers: ansible.cfg meta/categories.yml meta/distros.yml roles/**
from __future__ import annotations

import os
import unittest
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

from ruamel.yaml import YAML

from cli.administration.inventory.provision.services.disabled_conflicts import (
    assert_services_disabled_inventory_consistency_from_env,
    find_services_disabled_conflicts,
)
from cli.administration.inventory.provision.services.disabler import (
    DISABLED_SERVICES_RECORD,
    apply_services_disabled,
    apply_services_disabled_from_env,
    find_presence_dependents,
    find_provider_roles,
    parse_services_disabled,
    reconcile_services_disabled_from_env,
    remove_roles_from_inventory,
)
from utils.cache.yaml import dump_yaml
from utils.roles.applications.services.registry import discover_role_services
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN


class TestParseServicesDisabled(unittest.TestCase):
    def test_space_separated(self):
        self.assertEqual(parse_services_disabled("oidc ldap"), ["oidc", "ldap"])

    def test_comma_separated(self):
        self.assertEqual(parse_services_disabled("oidc,ldap"), ["oidc", "ldap"])

    def test_mixed(self):
        self.assertEqual(
            parse_services_disabled("oidc, ldap matomo"), ["oidc", "ldap", "matomo"]
        )

    def test_empty(self):
        self.assertEqual(parse_services_disabled(""), [])

    def test_whitespace_only(self):
        self.assertEqual(parse_services_disabled("   "), [])


class TestFindProviderRoles(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.roles_dir = Path(self.tmp.name) / "roles"
        self.roles_dir.mkdir()

    def _make_role(self, role_name: str, services: dict) -> None:
        role_dir = self.roles_dir / role_name
        (role_dir / "meta").mkdir(parents=True)
        (role_dir / "vars").mkdir(parents=True)
        dump_yaml(role_dir / ROLE_FILE_META_SERVICES, services)
        dump_yaml(role_dir / ROLE_FILE_VARS_MAIN, {"application_id": role_name})

    def test_finds_shared_provider_role(self):
        self._make_role(
            "web-app-matomo",
            {"matomo": {"image": "matomo", "shared": True}},
        )
        result = find_provider_roles(["matomo"], self.roles_dir)
        self.assertEqual(result, {"matomo": "web-app-matomo"})

    def test_resolves_provider_via_provides_alias(self):
        self._make_role(
            "web-app-mailu",
            {"mailu": {"image": "mailu", "shared": True, "provides": "email"}},
        )
        result = find_provider_roles(["email"], self.roles_dir)
        self.assertEqual(result, {"email": "web-app-mailu"})

    def test_ignores_service_that_is_not_shared_or_provides(self):
        self._make_role(
            "svc-db-openldap",
            {"ldap": {"enabled": True}},
        )
        result = find_provider_roles(["ldap"], self.roles_dir)
        self.assertEqual(result, {})

    def test_no_match(self):
        self._make_role("web-app-foo", {"foo": {"image": "foo", "shared": True}})
        result = find_provider_roles(["oidc"], self.roles_dir)
        self.assertEqual(result, {})

    def test_multiple_services(self):
        self._make_role(
            "web-app-matomo",
            {"matomo": {"image": "matomo", "shared": True}},
        )
        self._make_role(
            "web-app-dashboard",
            {"dashboard": {"image": "port-ui", "shared": True}},
        )
        result = find_provider_roles(["matomo", "dashboard"], self.roles_dir)
        self.assertEqual(
            result,
            {
                "matomo": "web-app-matomo",
                "dashboard": "web-app-dashboard",
            },
        )


class TestRemoveRolesFromInventory(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.yaml_rt = YAML(typ="rt")
        self.yaml_rt.preserve_quotes = True
        self.inventory = self.root / "devices.yml"

    def _write(self, data: dict) -> None:
        with self.inventory.open("w") as f:
            self.yaml_rt.dump(data, f)

    def _read(self) -> dict:
        with self.inventory.open("r") as f:
            return self.yaml_rt.load(f)

    def test_removes_existing_group(self):
        self._write(
            {
                "all": {
                    "children": {
                        "web-app-matomo": {"hosts": {"localhost": {}}},
                        "web-app-nextcloud": {"hosts": {"localhost": {}}},
                    }
                }
            }
        )
        remove_roles_from_inventory(self.inventory, ["web-app-matomo"])
        result = self._read()
        self.assertNotIn("web-app-matomo", result["all"]["children"])
        self.assertIn("web-app-nextcloud", result["all"]["children"])

    def test_skips_missing_group(self):
        self._write(
            {"all": {"children": {"web-app-nextcloud": {"hosts": {"localhost": {}}}}}}
        )
        remove_roles_from_inventory(self.inventory, ["web-app-matomo"])
        result = self._read()
        self.assertIn("web-app-nextcloud", result["all"]["children"])

    def test_no_op_on_missing_file(self):
        missing = self.root / "nonexistent.yml"
        remove_roles_from_inventory(missing, ["web-app-matomo"])
        self.assertFalse(missing.exists())

    def test_no_op_on_empty_list(self):
        self._write({"all": {"children": {"web-app-foo": {}}}})
        remove_roles_from_inventory(self.inventory, [])
        result = self._read()
        self.assertIn("web-app-foo", result["all"]["children"])


class TestApplyServicesDisabled(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.yaml_rt = YAML(typ="rt")
        self.yaml_rt.preserve_quotes = True
        self.host_vars = self.root / "host_vars.yml"
        self.inventory = self.root / "devices.yml"
        self.roles_dir = self.root / "roles"
        self.roles_dir.mkdir()

    def _write_host_vars(self, data: dict) -> None:
        with self.host_vars.open("w") as f:
            self.yaml_rt.dump(data, f)

    def _read_host_vars(self) -> dict:
        with self.host_vars.open("r") as f:
            return self.yaml_rt.load(f)

    def _write_inventory(self, data: dict) -> None:
        with self.inventory.open("w") as f:
            self.yaml_rt.dump(data, f)

    def _read_inventory(self) -> dict:
        with self.inventory.open("r") as f:
            return self.yaml_rt.load(f)

    def _make_role(self, role_name: str, services: dict) -> None:
        role_dir = self.roles_dir / role_name
        (role_dir / "meta").mkdir(parents=True)
        (role_dir / "vars").mkdir(parents=True)
        dump_yaml(role_dir / ROLE_FILE_META_SERVICES, services)
        dump_yaml(role_dir / ROLE_FILE_VARS_MAIN, {"application_id": role_name})

    def test_a_role_without_shared_in_its_contract_does_not_get_one(self):
        self._write_host_vars(
            {"applications": {"web-svc-cdn": {"services": {"dashboard": {}}}}}
        )
        self._make_role("web-svc-cdn", {"dashboard": {"enabled": False}})

        apply_services_disabled(self.host_vars, ["dashboard"], self.roles_dir)

        service = self._read_host_vars()["applications"]["web-svc-cdn"]["services"][
            "dashboard"
        ]
        self.assertEqual(False, service["enabled"])
        self.assertNotIn("shared", service)

    def test_a_role_declaring_both_toggles_still_gets_both(self):
        self._write_host_vars(
            {"applications": {"web-app-nextcloud": {"services": {"dashboard": {}}}}}
        )
        self._make_role(
            "web-app-nextcloud", {"dashboard": {"enabled": True, "shared": True}}
        )

        apply_services_disabled(self.host_vars, ["dashboard"], self.roles_dir)

        service = self._read_host_vars()["applications"]["web-app-nextcloud"][
            "services"
        ]["dashboard"]
        self.assertEqual(False, service["enabled"])
        self.assertEqual(False, service["shared"])

    def test_disables_service_in_host_vars_and_removes_from_inventory(self):
        self._write_host_vars(
            {
                "applications": {
                    "web-app-nextcloud": {
                        "services": {"matomo": {"enabled": True, "shared": True}}
                    }
                }
            }
        )
        self._write_inventory(
            {
                "all": {
                    "children": {
                        "web-app-matomo": {"hosts": {"localhost": {}}},
                        "web-app-nextcloud": {"hosts": {"localhost": {}}},
                    }
                }
            }
        )
        self._make_role(
            "web-app-matomo", {"matomo": {"image": "matomo", "shared": True}}
        )
        self._make_role(
            "web-app-nextcloud", {"matomo": {"enabled": True, "shared": True}}
        )

        apply_services_disabled(
            self.host_vars,
            ["matomo"],
            inventory_file=self.inventory,
            roles_dir=self.roles_dir,
        )

        hv = self._read_host_vars()
        self.assertFalse(
            hv["applications"]["web-app-nextcloud"]["services"]["matomo"]["enabled"]
        )

        inv = self._read_inventory()
        self.assertNotIn("web-app-matomo", inv["all"]["children"])
        self.assertIn("web-app-nextcloud", inv["all"]["children"])

    def test_disables_matching_service(self):
        self._write_host_vars(
            {
                "applications": {
                    "web-app-nextcloud": {
                        "services": {
                            "oidc": {"enabled": True, "shared": True},
                            "mariadb": {"enabled": True, "shared": True},
                        }
                    }
                }
            }
        )
        self._make_role(
            "web-app-nextcloud", {"oidc": {"enabled": True, "shared": True}}
        )
        apply_services_disabled(self.host_vars, ["oidc"], roles_dir=self.roles_dir)
        result = self._read_host_vars()
        svc = result["applications"]["web-app-nextcloud"]["services"]
        self.assertFalse(svc["oidc"]["enabled"])
        self.assertFalse(svc["oidc"]["shared"])
        self.assertTrue(svc["mariadb"]["enabled"])

    def test_creates_missing_service_entry_when_role_defines_it(self):
        self._write_host_vars(
            {
                "applications": {
                    "web-app-matomo": {"services": {"matomo": {"enabled": True}}}
                }
            }
        )
        self._make_role("web-app-matomo", {"oidc": {"enabled": True, "shared": True}})
        apply_services_disabled(self.host_vars, ["oidc"], roles_dir=self.roles_dir)
        result = self._read_host_vars()
        self.assertTrue(
            result["applications"]["web-app-matomo"]["services"]["matomo"]["enabled"]
        )
        oidc = result["applications"]["web-app-matomo"]["services"]["oidc"]
        self.assertFalse(oidc["enabled"])
        self.assertFalse(oidc["shared"])

    def test_skips_app_whose_role_does_not_define_service(self):
        self._write_host_vars(
            {
                "applications": {
                    "web-app-matomo": {"services": {"matomo": {"enabled": True}}}
                }
            }
        )
        self._make_role("web-app-matomo", {"matomo": {"image": "matomo"}})
        apply_services_disabled(self.host_vars, ["oidc"], roles_dir=self.roles_dir)
        result = self._read_host_vars()
        self.assertNotIn(
            "oidc",
            result["applications"]["web-app-matomo"]["services"],
        )

    def test_flips_a_service_a_variant_baked_without_the_role_declaring_it(self):
        self._write_host_vars(
            {
                "applications": {
                    "web-app-openbao": {
                        "services": {"lam": {"enabled": True, "shared": True}}
                    }
                }
            }
        )
        self._make_role("web-app-openbao", {"ldap": {"enabled": True, "shared": True}})

        apply_services_disabled(self.host_vars, ["lam"], roles_dir=self.roles_dir)

        lam = self._read_host_vars()["applications"]["web-app-openbao"]["services"][
            "lam"
        ]
        self.assertFalse(lam["enabled"])
        self.assertFalse(lam["shared"])

    def test_a_variant_baked_service_keeps_the_flag_set_it_already_had(self):
        self._write_host_vars(
            {
                "applications": {
                    "web-app-moodle": {"services": {"lam": {"enabled": True}}}
                }
            }
        )
        self._make_role("web-app-moodle", {"ldap": {"enabled": True}})

        apply_services_disabled(self.host_vars, ["lam"], roles_dir=self.roles_dir)

        lam = self._read_host_vars()["applications"]["web-app-moodle"]["services"][
            "lam"
        ]
        self.assertFalse(lam["enabled"])
        self.assertNotIn("shared", lam)

    def test_creates_compose_section_for_app_without_compose(self):
        self._write_host_vars(
            {
                "applications": {
                    "web-app-foo": {"credentials": {"password": "secret"}},
                }
            }
        )
        self._make_role("web-app-foo", {"matomo": {"enabled": True, "shared": True}})
        apply_services_disabled(self.host_vars, ["matomo"], roles_dir=self.roles_dir)
        result = self._read_host_vars()
        svc = result["applications"]["web-app-foo"]["services"]["matomo"]
        self.assertFalse(svc["enabled"])
        self.assertFalse(svc["shared"])

    def test_creates_app_entry_when_not_in_host_vars(self):
        self._write_host_vars({"applications": {}})
        self._make_role("web-app-bar", {"matomo": {"enabled": True, "shared": True}})
        apply_services_disabled(self.host_vars, ["matomo"], roles_dir=self.roles_dir)
        result = self._read_host_vars()
        svc = result["applications"]["web-app-bar"]["services"]["matomo"]
        self.assertFalse(svc["enabled"])
        self.assertFalse(svc["shared"])

    def test_no_op_on_empty_list(self):
        self._write_host_vars({"applications": {}})
        apply_services_disabled(self.host_vars, [], roles_dir=self.roles_dir)
        self.assertEqual(self._read_host_vars(), {"applications": {}})

    def test_no_op_when_file_missing(self):
        missing = self.root / "nonexistent.yml"
        apply_services_disabled(missing, ["oidc"], roles_dir=self.roles_dir)
        self.assertFalse(missing.exists())

    def test_multiple_apps_and_services(self):
        self._write_host_vars(
            {
                "applications": {
                    "app-a": {"services": {"oidc": {"enabled": True, "shared": True}}},
                    "app-b": {"services": {"ldap": {"enabled": True, "shared": True}}},
                }
            }
        )
        self._make_role("app-a", {"oidc": {"enabled": True, "shared": True}})
        self._make_role("app-b", {"ldap": {"enabled": True, "shared": True}})
        apply_services_disabled(
            self.host_vars, ["oidc", "ldap"], roles_dir=self.roles_dir
        )
        result = self._read_host_vars()
        self.assertFalse(result["applications"]["app-a"]["services"]["oidc"]["enabled"])
        self.assertFalse(result["applications"]["app-b"]["services"]["ldap"]["enabled"])


COTURN_GATE = "{{ 'web-svc-coturn' in group_names }}"


class TestPresenceDependents(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.yaml_rt = YAML(typ="rt")
        self.yaml_rt.preserve_quotes = True
        self.host_vars = self.root / "host_vars.yml"
        self.roles_dir = self.root / "roles"
        self.roles_dir.mkdir()
        self._make_role(
            "web-svc-coturn", {"coturn": {"image": "coturn", "shared": True}}
        )
        self._make_role(
            "web-app-matomo", {"matomo": {"image": "matomo", "shared": True}}
        )

    def _make_role(self, role_name: str, services: dict) -> None:
        role_dir = self.roles_dir / role_name
        (role_dir / "meta").mkdir(parents=True)
        (role_dir / "vars").mkdir(parents=True)
        dump_yaml(role_dir / ROLE_FILE_META_SERVICES, services)
        dump_yaml(role_dir / ROLE_FILE_VARS_MAIN, {"application_id": role_name})

    def _consumer(self, key: str, enabled: str, *, shared: bool) -> None:
        entry = {"enabled": enabled, **({"shared": enabled} if shared else {})}
        self._make_role(
            "web-app-nextcloud", {"coturn": {"enabled": COTURN_GATE}, key: entry}
        )
        pinned = {"enabled": True, **({"shared": True} if shared else {})}
        with self.host_vars.open("w") as f:
            self.yaml_rt.dump(
                {"applications": {"web-app-nextcloud": {"services": {key: pinned}}}}, f
            )

    def _disable(self, tokens: list[str]) -> dict:
        apply_services_disabled(self.host_vars, tokens, roles_dir=self.roles_dir)
        with self.host_vars.open("r") as f:
            return dict(
                self.yaml_rt.load(f)["applications"]["web-app-nextcloud"]["services"]
            )

    def test_an_entry_gated_on_the_disabled_provider_is_flipped(self):
        self._consumer("talk", COTURN_GATE, shared=True)

        services = self._disable(["web-svc-coturn"])

        self.assertEqual({"enabled": False, "shared": False}, dict(services["talk"]))

    def test_the_service_key_of_the_provider_flips_the_gated_entry_too(self):
        self._consumer("talk", COTURN_GATE, shared=True)

        services = self._disable(["coturn"])

        self.assertEqual({"enabled": False, "shared": False}, dict(services["talk"]))

    def test_double_quotes_and_tight_spacing_still_match(self):
        self._consumer("talk", '{{"web-svc-coturn" in group_names}}', shared=True)

        services = self._disable(["web-svc-coturn"])

        self.assertEqual({"enabled": False, "shared": False}, dict(services["talk"]))

    def test_a_negated_gate_is_left_alone(self):
        self._consumer(
            "fallback", "{{ 'web-svc-coturn' not in group_names }}", shared=True
        )

        services = self._disable(["web-svc-coturn"])

        self.assertEqual({"enabled": True, "shared": True}, dict(services["fallback"]))

    def test_a_compound_gate_is_left_alone(self):
        self._consumer(
            "talk",
            "{{ 'web-svc-coturn' in group_names and 'svc-net-tor' not in group_names }}",
            shared=True,
        )

        services = self._disable(["web-svc-coturn"])

        self.assertEqual({"enabled": True, "shared": True}, dict(services["talk"]))

    def test_a_gate_on_a_variable_is_left_alone(self):
        self._consumer("talk", "{{ TURN_PROVIDER in group_names }}", shared=True)

        services = self._disable(["web-svc-coturn"])

        self.assertEqual({"enabled": True, "shared": True}, dict(services["talk"]))

    def test_a_gate_on_another_provider_is_left_alone(self):
        self._consumer("talk", "{{ 'web-app-matomo' in group_names }}", shared=True)

        services = self._disable(["web-svc-coturn"])

        self.assertEqual({"enabled": True, "shared": True}, dict(services["talk"]))

    def test_a_gated_entry_without_shared_does_not_get_one(self):
        self._consumer("talk", COTURN_GATE, shared=False)

        services = self._disable(["web-svc-coturn"])

        self.assertEqual({"enabled": False}, dict(services["talk"]))

    def test_dependents_report_the_entry_and_its_provider(self):
        self._consumer("talk", COTURN_GATE, shared=True)

        self.assertEqual(
            [("web-app-nextcloud", "talk", "web-svc-coturn")],
            [
                dependent
                for dependent in find_presence_dependents(
                    {"web-svc-coturn"}, self.roles_dir
                )
                if dependent[1] != "coturn"
            ],
        )

    def _provision(self, disable: str) -> None:
        with unittest.mock.patch.dict(os.environ, {"disable": disable}):
            reconcile_services_disabled_from_env(self.host_vars, self.roles_dir)
            apply_services_disabled_from_env(self.host_vars, roles_dir=self.roles_dir)

    def test_a_provider_dropped_from_disable_releases_its_gated_entry(self):
        self._make_role(
            "web-app-nextcloud",
            {"coturn": {"enabled": COTURN_GATE}, "talk": {"enabled": COTURN_GATE}},
        )
        with self.host_vars.open("w") as f:
            self.yaml_rt.dump({"applications": {}}, f)

        self._provision("web-svc-coturn,matomo")
        self._provision("matomo")

        with self.host_vars.open("r") as f:
            services = self.yaml_rt.load(f)["applications"]["web-app-nextcloud"][
                "services"
            ]
        self.assertNotIn("talk", services)

    def test_a_provider_another_listed_key_keeps_disabled_holds_its_gated_entry(self):
        dump_yaml(
            self.roles_dir / "web-svc-coturn" / ROLE_FILE_META_SERVICES,
            {
                "coturn": {"image": "coturn", "shared": True},
                "turn": {"enabled": True, "shared": True, "canonical": "coturn"},
            },
        )
        self._make_role(
            "web-app-nextcloud",
            {"coturn": {"enabled": COTURN_GATE}, "talk": {"enabled": COTURN_GATE}},
        )
        with self.host_vars.open("w") as f:
            self.yaml_rt.dump({"applications": {}}, f)
        self._provision("web-svc-coturn")

        with unittest.mock.patch.dict(os.environ, {"disable": "coturn"}):
            reconcile_services_disabled_from_env(self.host_vars, self.roles_dir)

        with self.host_vars.open("r") as f:
            services = self.yaml_rt.load(f)["applications"]["web-app-nextcloud"][
                "services"
            ]
        self.assertEqual({"enabled": False}, dict(services["talk"]))


class TestApplyServicesDisabledFromEnv(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.yaml_rt = YAML(typ="rt")
        self.yaml_rt.preserve_quotes = True
        self.host_vars = self.root / "host_vars.yml"
        self.roles_dir = self.root / "roles"
        self.roles_dir.mkdir()

    def _write(self, data: dict) -> None:
        with self.host_vars.open("w") as f:
            self.yaml_rt.dump(data, f)

    def _read(self) -> dict:
        with self.host_vars.open("r") as f:
            return self.yaml_rt.load(f)

    def _make_role(self, role_name: str, services: dict) -> None:
        role_dir = self.roles_dir / role_name
        (role_dir / "meta").mkdir(parents=True)
        (role_dir / "vars").mkdir(parents=True)
        dump_yaml(role_dir / ROLE_FILE_META_SERVICES, services)
        dump_yaml(role_dir / ROLE_FILE_VARS_MAIN, {"application_id": role_name})

    def test_reads_env_var(self):
        self._write(
            {
                "applications": {
                    "web-app-foo": {
                        "services": {"oidc": {"enabled": True, "shared": True}}
                    }
                }
            }
        )
        self._make_role("web-app-foo", {"oidc": {"enabled": True, "shared": True}})
        with unittest.mock.patch.dict(os.environ, {"disable": "oidc"}):
            apply_services_disabled_from_env(self.host_vars, roles_dir=self.roles_dir)
        result = self._read()
        self.assertFalse(
            result["applications"]["web-app-foo"]["services"]["oidc"]["enabled"]
        )

    def test_no_op_when_env_not_set(self):
        self._write({"applications": {}})
        env = {**os.environ, "disable": ""}
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            apply_services_disabled_from_env(self.host_vars, roles_dir=self.roles_dir)
        self.assertEqual(self._read(), {"applications": {}})


class TestServicesDisabledConflicts(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.roles_dir = self.root / "roles"
        self.roles_dir.mkdir()
        self.inventory_dir = self.root / "inventory"
        self.inventory_dir.mkdir()
        self.inventory_file = self.inventory_dir / "devices.yml"
        self.host_vars_dir = self.inventory_dir / "host_vars"
        self.host_vars_dir.mkdir()
        self.host_vars_file = self.host_vars_dir / "localhost.yml"
        self.yaml_rt = YAML(typ="rt")
        self.yaml_rt.preserve_quotes = True

    def _make_role(self, role_name: str, services: dict) -> None:
        role_dir = self.roles_dir / role_name
        (role_dir / "meta").mkdir(parents=True)
        (role_dir / "vars").mkdir(parents=True)
        dump_yaml(role_dir / ROLE_FILE_META_SERVICES, services)
        dump_yaml(role_dir / ROLE_FILE_VARS_MAIN, {"application_id": role_name})

    def _write_inventory(self, data: dict) -> None:
        with self.inventory_file.open("w") as f:
            self.yaml_rt.dump(data, f)

    def _write_host_vars(self, data: dict) -> None:
        with self.host_vars_file.open("w") as f:
            self.yaml_rt.dump(data, f)

    def test_reports_provider_role_conflict_for_provides_alias(self):
        self._make_role(
            "web-app-mailu",
            {"mailu": {"image": "mailu", "provides": "email", "shared": True}},
        )
        self._make_role(
            "web-app-fider",
            {"email": {"enabled": False, "shared": False}},
        )
        self._write_inventory(
            {
                "all": {
                    "children": {
                        "web-app-mailu": {"hosts": {"localhost": {}}},
                        "web-app-fider": {"hosts": {"localhost": {}}},
                    }
                }
            }
        )
        self._write_host_vars(
            {
                "applications": {
                    "web-app-fider": {
                        "services": {"email": {"enabled": False, "shared": False}}
                    }
                }
            }
        )

        conflicts = find_services_disabled_conflicts(
            inventory_dir=self.inventory_dir,
            services=["email"],
            roles_dir=self.roles_dir,
        )

        self.assertEqual(len(conflicts), 1)
        self.assertIn("provider role 'web-app-mailu'", conflicts[0])

    def test_reports_enabled_service_conflict_for_deployed_app(self):
        self._make_role(
            "web-app-fider",
            {"email": {"enabled": True, "shared": True}},
        )
        self._write_inventory(
            {"all": {"children": {"web-app-fider": {"hosts": {"localhost": {}}}}}}
        )
        self._write_host_vars(
            {
                "applications": {
                    "web-app-fider": {
                        "services": {"email": {"enabled": True, "shared": True}}
                    }
                }
            }
        )

        conflicts = find_services_disabled_conflicts(
            inventory_dir=self.inventory_dir,
            services=["email"],
            roles_dir=self.roles_dir,
        )

        self.assertEqual(len(conflicts), 1)
        self.assertIn("enabled=True, shared=True", conflicts[0])

    def test_assert_from_env_noops_when_inventory_is_consistent(self):
        self._make_role(
            "web-app-fider",
            {"email": {"enabled": False, "shared": False}},
        )
        self._write_inventory(
            {"all": {"children": {"web-app-fider": {"hosts": {"localhost": {}}}}}}
        )
        self._write_host_vars(
            {
                "applications": {
                    "web-app-fider": {
                        "services": {"email": {"enabled": False, "shared": False}}
                    }
                }
            }
        )

        with unittest.mock.patch.dict(os.environ, {"disable": "email"}):
            assert_services_disabled_inventory_consistency_from_env(
                inventory_dir=self.inventory_dir,
                roles_dir=self.roles_dir,
            )


class TestReconcileServicesDisabledFromEnv(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.yaml_rt = YAML(typ="rt")
        self.yaml_rt.preserve_quotes = True
        self.host_vars = self.root / "host_vars.yml"
        self.roles_dir = self.root / "roles"
        self.roles_dir.mkdir()
        self.provider_entry = {"image": "seaweedfs", "enabled": True, "shared": True}
        self._make_role("web-svc-seaweedfs", {"seaweedfs": self.provider_entry})
        self._make_role(
            "web-app-bookwyrm",
            {
                "seaweedfs": {
                    "enabled": "{{ 'web-svc-seaweedfs' in group_names }}",
                    "shared": "{{ 'web-svc-seaweedfs' in group_names }}",
                },
                "fixture": {"enabled": False, "shared": False},
            },
        )
        self._make_role("web-app-fixture", {"fixture": self.provider_entry})
        self._write({"applications": {}})

    def _make_role(self, role_name: str, services: dict) -> None:
        role_dir = self.roles_dir / role_name
        (role_dir / "meta").mkdir(parents=True)
        (role_dir / "vars").mkdir(parents=True)
        dump_yaml(role_dir / ROLE_FILE_META_SERVICES, services)
        dump_yaml(role_dir / ROLE_FILE_VARS_MAIN, {"application_id": role_name})

    def _write(self, data: dict) -> None:
        with self.host_vars.open("w") as f:
            self.yaml_rt.dump(data, f)

    def _read(self) -> dict:
        with self.host_vars.open("r") as f:
            return self.yaml_rt.load(f)

    def _provision(self, disable: str) -> None:
        with unittest.mock.patch.dict(os.environ, {"disable": disable}):
            reconcile_services_disabled_from_env(self.host_vars, self.roles_dir)
            apply_services_disabled_from_env(self.host_vars, roles_dir=self.roles_dir)

    def _services(self, app_id: str) -> dict:
        return self._read()["applications"][app_id].get("services", {})

    def test_a_provider_dropped_from_disable_is_a_registry_provider_again(self):
        self._provision("fixture,seaweedfs")
        self._provision("fixture")

        override = self._services("web-svc-seaweedfs").get("seaweedfs", {})
        self.assertNotIn("enabled", override)
        self.assertNotIn("shared", override)
        config = {"services": {"seaweedfs": {**self.provider_entry, **override}}}
        self.assertIn("seaweedfs", discover_role_services("web-svc-seaweedfs", config))
        self.assertNotIn("seaweedfs", self._services("web-app-bookwyrm"))

    def test_a_key_still_listed_stays_disabled(self):
        self._provision("fixture,seaweedfs")
        self._provision("fixture")

        self.assertEqual(
            {"enabled": False, "shared": False},
            dict(self._services("web-app-fixture")["fixture"]),
        )
        self.assertEqual(["fixture"], list(self._read()[DISABLED_SERVICES_RECORD]))

    def test_a_toggle_written_true_after_the_disable_survives(self):
        self._provision("seaweedfs")
        hv = self._read()
        consumer = hv["applications"]["web-app-bookwyrm"]["services"]["seaweedfs"]
        consumer["enabled"] = True
        self._write(hv)

        self._provision("")

        self.assertEqual(
            {"enabled": True},
            dict(self._services("web-app-bookwyrm")["seaweedfs"]),
        )
        self.assertNotIn(DISABLED_SERVICES_RECORD, self._read())

    def test_a_false_toggle_no_disable_run_recorded_is_left_alone(self):
        self._write(
            {
                "applications": {
                    "web-app-bookwyrm": {
                        "services": {"seaweedfs": {"enabled": False, "shared": False}}
                    }
                }
            }
        )

        self._provision("")

        self.assertEqual(
            {"enabled": False, "shared": False},
            dict(self._services("web-app-bookwyrm")["seaweedfs"]),
        )


if __name__ == "__main__":
    unittest.main()
