"""Unit tests for ``cli.administration.inventory.validate.applications``."""

from __future__ import annotations

import unittest

from cli.administration.inventory.validate.applications import (
    compare_application_keys,
)


class TestCompareApplicationKeys(unittest.TestCase):
    def test_all_keys_present_in_defaults_returns_empty(self):
        apps = {"app1": {"services": {"port": 8080}}}
        defaults = {"app1": {"services": {"port": 8080}}}
        self.assertEqual(
            compare_application_keys(apps, defaults, "src", open_paths={}), []
        )

    def test_unknown_application_is_flagged(self):
        apps = {"unknown": {"services": {"port": 8080}}}
        defaults = {"app1": {"services": {"port": 8080}}}
        result = compare_application_keys(apps, defaults, "src", open_paths={})
        self.assertEqual(len(result), 1)
        self.assertIn("Unknown application 'unknown'", result[0])

    def test_missing_default_for_extra_key_is_flagged(self):
        apps = {"app1": {"services": {"port": 8080, "extra": True}}}
        defaults = {"app1": {"services": {"port": 8080}}}
        result = compare_application_keys(apps, defaults, "src", open_paths={})
        self.assertEqual(len(result), 1)
        self.assertIn("services.extra", result[0])

    def test_credentials_keys_are_skipped(self):
        apps = {
            "app1": {
                "secrets": {"credentials": {"api_key": "secret"}},
                "services": {"port": 8080},
            }
        }
        defaults = {"app1": {"services": {"port": 8080}}}
        self.assertEqual(
            compare_application_keys(apps, defaults, "src", open_paths={}), []
        )

    def test_variants_keys_are_legal(self):
        """Regression for web-opt-rdr-www: variants.yml-only keys must
        not trigger ``Missing default``."""
        apps = {
            "app1": {
                "services": {
                    "port": 8080,
                    "dashboard": {"enabled": True, "shared": True},
                }
            }
        }
        defaults = {"app1": {"services": {"port": 8080}}}
        variants = {
            "app1": [
                {"services": {"dashboard": {"enabled": True, "shared": True}}},
                {"services": {"dashboard": {"enabled": False, "shared": False}}},
            ]
        }
        self.assertEqual(
            compare_application_keys(apps, defaults, "src", variants, open_paths={}), []
        )

    def test_variants_union_of_all_variants(self):
        """Allow-set is the union across ALL variants, not just one."""
        apps = {"app1": {"services": {"x": 1, "y": 2}}}
        defaults = {"app1": {"services": {}}}
        variants = {
            "app1": [
                {"services": {"x": 1}},
                {"services": {"y": 2}},
            ]
        }
        self.assertEqual(
            compare_application_keys(apps, defaults, "src", variants, open_paths={}), []
        )

    def test_no_variants_arg_falls_back_to_defaults_only(self):
        apps = {"app1": {"services": {"dashboard": True}}}
        defaults = {"app1": {"services": {}}}
        result = compare_application_keys(apps, defaults, "src", None, open_paths={})
        self.assertEqual(len(result), 1)
        self.assertIn("services.dashboard", result[0])

    def test_source_path_appears_in_error(self):
        apps = {"app1": {"services": {"unknown": True}}}
        defaults = {"app1": {"services": {}}}
        result = compare_application_keys(
            apps, defaults, "host_vars/foo.yml", open_paths={}
        )
        self.assertTrue(result[0].startswith("host_vars/foo.yml:"))

    def test_key_typo_in_variants_still_rejected(self):
        """Variants widen legal_keys but only with what they actually
        declare — typos elsewhere remain caught."""
        apps = {"app1": {"services": {"dashbaord": True}}}
        defaults = {"app1": {"services": {}}}
        variants = {"app1": [{"services": {"dashboard": True}}]}
        result = compare_application_keys(
            apps, defaults, "src", variants, open_paths={}
        )
        self.assertEqual(len(result), 1)
        self.assertIn("services.dashbaord", result[0])

    def test_custom_role_declaration_keys_are_legal(self):
        apps = {
            "web-app-cst-demo": {
                "custom": True,
                "source": {"url": "https://x/y.git", "version": "v1", "path": "r"},
                "services": {"port": 8080},
            }
        }
        defaults = {"web-app-cst-demo": {"services": {"port": 8080}}}
        self.assertEqual(
            compare_application_keys(apps, defaults, "src", open_paths={}), []
        )

    def test_declaration_keys_on_an_in_tree_role_are_flagged(self):
        apps = {"app1": {"custom": True, "source": {"url": "https://x/y.git"}}}
        defaults = {"app1": {"services": {}}}
        result = compare_application_keys(apps, defaults, "src", open_paths={})
        self.assertEqual(3, len(result))
        self.assertTrue(any(err.endswith("app1: custom") for err in result))


class TestModeSwitchOverrides(unittest.TestCase):
    def _errors(self, services: dict) -> list[str]:
        apps = {"sys-svc-sshd": {"services": services}}
        defaults = {"sys-svc-sshd": {"services": {"svc-sshd": {"lifecycle": "beta"}}}}
        return compare_application_keys(apps, defaults, "src", open_paths={})

    def test_the_primary_entity_switches_need_no_default(self):
        services = {
            "svc-sshd": {"debug": {"enabled": True}, "validate": {"enabled": False}}
        }
        self.assertEqual(self._errors(services), [])

    def test_an_extra_key_under_a_switch_is_flagged(self):
        result = self._errors({"svc-sshd": {"debug": {"enabled": True, "level": 3}}})
        self.assertEqual(
            result,
            ["src: Missing default for sys-svc-sshd: services.svc-sshd.debug.level"],
        )

    def test_a_switch_on_another_entity_is_flagged(self):
        result = self._errors({"sshd": {"debug": {"enabled": True}}})
        self.assertEqual(3, len(result))
        self.assertIn(
            "src: Missing default for sys-svc-sshd: services.sshd.debug.enabled", result
        )


def _open_defaults() -> dict:
    return {"app1": {"services": {"wp": {"options": {"a": 1}, "title": "t"}}}}


def _opened() -> dict:
    return {"app1": {"services.wp.options"}}


class TestOpenSubtrees(unittest.TestCase):
    def _errors(self, services: dict, open_paths: dict) -> list[str]:
        apps = {"app1": {"services": services}}
        return compare_application_keys(
            apps, _open_defaults(), "src", open_paths=open_paths
        )

    def test_an_open_subtree_accepts_an_unknown_child(self):
        services = {"wp": {"options": {"blogdescription": "x"}}}
        self.assertEqual(self._errors(services, _opened()), [])

    def test_an_open_subtree_accepts_nested_unknown_keys(self):
        services = {"wp": {"options": {"plugin": {"deep": 1}}}}
        self.assertEqual(self._errors(services, _opened()), [])

    def test_the_same_child_fails_without_the_marker(self):
        result = self._errors({"wp": {"options": {"blogdescription": "x"}}}, {})
        self.assertEqual(len(result), 1)
        self.assertIn(
            "Missing default for app1: services.wp.options.blogdescription", result[0]
        )

    def test_a_sibling_of_an_open_subtree_stays_strict(self):
        result = self._errors({"wp": {"titel": "typo"}}, _opened())
        self.assertEqual(len(result), 1)
        self.assertIn("services.wp.titel", result[0])

    def test_the_open_path_ends_at_a_key_boundary(self):
        result = self._errors({"wp": {"optionsx": 1}}, _opened())
        self.assertEqual(len(result), 1)
        self.assertIn("services.wp.optionsx", result[0])

    def test_another_application_does_not_inherit_the_open_subtree(self):
        apps = {"app2": {"services": {"wp": {"options": {"blogdescription": "x"}}}}}
        defaults = {**_open_defaults(), "app2": _open_defaults()["app1"]}
        result = compare_application_keys(apps, defaults, "src", open_paths=_opened())
        self.assertEqual(len(result), 1)
        self.assertIn("app2: services.wp.options.blogdescription", result[0])


ROUTE_DEFAULTS = {
    "kc": {
        "services": {"keycloak": {"image": "kc"}},
        "routes": {
            "paths": {"admin": {"location": "^~ /admin", "class": "administrator"}},
            "ports": {"keycloak": {"http": "internal"}},
        },
    }
}


def _route_errors(routes) -> list[str]:
    return compare_application_keys(
        {"kc": {"routes": routes}}, ROUTE_DEFAULTS, "src", open_paths={}
    )


class TestRouteOverrides(unittest.TestCase):
    def test_a_route_class_override_is_legal(self):
        self.assertEqual(_route_errors({"paths": {"admin": {"class": "internal"}}}), [])
        self.assertEqual(_route_errors({"ports": {"keycloak": {"http": "public"}}}), [])

    def test_a_route_location_override_is_reported(self):
        result = _route_errors({"paths": {"admin": {"location": "/"}}})
        self.assertEqual(len(result), 1)
        self.assertIn("routes.paths.admin.location", result[0])

    def test_an_undeclared_route_is_reported(self):
        result = _route_errors({"paths": {"console": {"class": "internal"}}})
        self.assertTrue(result)
        self.assertTrue(all("routes.paths.console" in error for error in result))

    def test_a_raw_cidr_under_routes_is_reported(self):
        result = _route_errors({"paths": {"admin": {"class": "10.0.0.0/8"}}})
        self.assertEqual(len(result), 1)
        self.assertIn("routes.paths.admin.class", result[0])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
