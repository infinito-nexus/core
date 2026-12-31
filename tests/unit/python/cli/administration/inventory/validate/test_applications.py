# covers: ansible.cfg meta/categories.yml meta/distros.yml roles/**
"""Unit tests for ``cli.administration.inventory.validate.applications``."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from cli.administration.inventory.validate.applications import (
    RoleContract,
    compare_application_keys,
    read_contract,
)
from cli.administration.roles.marker import marker_text
from utils.roles.custom import MARKER_FILE
from utils.roles.mapping import ROLE_FILE_META_SERVICES


def _compare(
    apps: dict,
    defaults: dict,
    variants: dict | None = None,
    open_paths: dict | None = None,
    pulled: tuple | set = (),
) -> list[str]:
    contract = RoleContract(defaults, variants or {}, open_paths or {}, pulled)
    return compare_application_keys(apps, "src", contract)


class TestOptedInOfficialRole(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.roles = Path(tmp.name) / "roles"
        self.roles.mkdir()
        self.apps = {"web-app-demo": {}}

    def errors(self) -> list[str]:
        return compare_application_keys(
            self.apps, "src", read_contract(str(self.roles))
        )

    def test_an_opted_in_role_is_unknown_before_the_pull(self):
        self.assertEqual(["src: Unknown application 'web-app-demo'"], self.errors())

    def test_an_opted_in_role_is_known_once_pulled(self):
        role = self.roles / "web-app-demo"
        (role / ROLE_FILE_META_SERVICES).parent.mkdir(parents=True)
        (role / ROLE_FILE_META_SERVICES).write_text(
            "demo:\n  enabled: true\n", encoding="utf-8"
        )
        (role / MARKER_FILE).write_text(
            marker_text("web-app-demo", "web-app-demo", "x", "", "", ""),
            encoding="utf-8",
        )
        self.assertEqual([], self.errors())


class TestCompareApplicationKeys(unittest.TestCase):
    def test_all_keys_present_in_defaults_returns_empty(self):
        apps = {"app1": {"services": {"port": 8080}}}
        defaults = {"app1": {"services": {"port": 8080}}}
        self.assertEqual(_compare(apps, defaults), [])

    def test_unknown_application_is_flagged(self):
        apps = {"unknown": {"services": {"port": 8080}}}
        defaults = {"app1": {"services": {"port": 8080}}}
        result = _compare(apps, defaults)
        self.assertEqual(len(result), 1)
        self.assertIn("Unknown application 'unknown'", result[0])

    def test_missing_default_for_extra_key_is_flagged(self):
        apps = {"app1": {"services": {"port": 8080, "extra": True}}}
        defaults = {"app1": {"services": {"port": 8080}}}
        result = _compare(apps, defaults)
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
        self.assertEqual(_compare(apps, defaults), [])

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
        self.assertEqual(_compare(apps, defaults, variants=variants), [])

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
        self.assertEqual(_compare(apps, defaults, variants=variants), [])

    def test_no_variants_falls_back_to_defaults_only(self):
        apps = {"app1": {"services": {"dashboard": True}}}
        defaults = {"app1": {"services": {}}}
        result = _compare(apps, defaults)
        self.assertEqual(len(result), 1)
        self.assertIn("services.dashboard", result[0])

    def test_source_path_appears_in_error(self):
        apps = {"app1": {"services": {"unknown": True}}}
        defaults = {"app1": {"services": {}}}
        result = compare_application_keys(
            apps, "host_vars/foo.yml", RoleContract(defaults, {}, {}, ())
        )
        self.assertTrue(result[0].startswith("host_vars/foo.yml:"))

    def test_key_typo_in_variants_still_rejected(self):
        """Variants widen legal_keys but only with what they actually
        declare — typos elsewhere remain caught."""
        apps = {"app1": {"services": {"dashbaord": True}}}
        defaults = {"app1": {"services": {}}}
        variants = {"app1": [{"services": {"dashboard": True}}]}
        result = _compare(apps, defaults, variants=variants)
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
        self.assertEqual(_compare(apps, defaults), [])

    def test_declaration_keys_of_a_pulled_role_without_prefix_are_legal(self):
        apps = {
            "web-app-demo": {
                "custom": True,
                "source": {"url": "https://x/y.git", "version": "v1", "path": "r"},
            }
        }
        defaults = {"web-app-demo": {"services": {}}}
        self.assertEqual([], _compare(apps, defaults, pulled={"web-app-demo"}))
        self.assertEqual(5, len(_compare(apps, defaults)))

    def test_a_fork_is_legal_on_a_pulled_role_only(self):
        fork = {"fork": {"url": "https://x/y.git", "version": "v1.0.0"}}
        defaults = {"web-app-demo": {"services": {}}}
        apps = {"web-app-demo": fork}
        self.assertEqual([], _compare(apps, defaults, pulled={"web-app-demo"}))
        self.assertEqual(
            [
                f"src: Missing default for web-app-demo: {key}"
                for key in ("fork", "fork.url", "fork.version")
            ],
            sorted(_compare(apps, defaults)),
        )

    def test_declaration_keys_on_an_in_tree_role_are_flagged(self):
        apps = {"app1": {"custom": True, "source": {"url": "https://x/y.git"}}}
        defaults = {"app1": {"services": {}}}
        result = _compare(apps, defaults)
        self.assertEqual(3, len(result))
        self.assertTrue(any(err.endswith("app1: custom") for err in result))


class TestModeSwitchOverrides(unittest.TestCase):
    def _errors(self, services: dict) -> list[str]:
        apps = {"sys-svc-sshd": {"services": services}}
        defaults = {"sys-svc-sshd": {"services": {"svc-sshd": {"lifecycle": "beta"}}}}
        return _compare(apps, defaults)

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


class TestOwnPostgresOverrides(unittest.TestCase):
    PROVIDER: ClassVar[dict] = {
        "services": {
            "postgres": {
                "image": "postgres",
                "version": "19",
                "upgrade": {"move_major": False, "backup_confirmed": False},
            }
        }
    }

    def _errors(self, postgres: dict, *, consumer: dict) -> list[str]:
        apps = {"app1": {"services": {"postgres": postgres}}}
        defaults = {"app1": {"services": consumer}, "svc-db-postgres": self.PROVIDER}
        return _compare(apps, defaults)

    def test_a_consumer_may_override_the_image_the_major_and_its_move(self):
        self.assertEqual(
            [],
            self._errors(
                {
                    "version": "20",
                    "image": "registry.example.org/postgres",
                    "upgrade": {"move_major": True},
                },
                consumer={"postgres": {"enabled": True}},
            ),
        )

    def test_settings_of_the_central_upgrade_stay_with_the_provider(self):
        self.assertEqual(
            [
                "src: Missing default for app1: services.postgres.upgrade.backup_confirmed"
            ],
            self._errors(
                {"upgrade": {"backup_confirmed": True}},
                consumer={"postgres": {"enabled": True}},
            ),
        )

    def test_an_application_without_postgres_has_no_major_to_override(self):
        self.assertIn(
            "src: Missing default for app1: services.postgres.version",
            self._errors({"version": "20"}, consumer={"mariadb": {"enabled": True}}),
        )


def _open_defaults() -> dict:
    return {"app1": {"services": {"wp": {"options": {"a": 1}, "title": "t"}}}}


def _opened() -> dict:
    return {"app1": {"services.wp.options"}}


class TestOpenSubtrees(unittest.TestCase):
    def _errors(self, services: dict, open_paths: dict) -> list[str]:
        apps = {"app1": {"services": services}}
        return _compare(apps, _open_defaults(), open_paths=open_paths)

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
        result = _compare(apps, defaults, open_paths=_opened())
        self.assertEqual(len(result), 1)
        self.assertIn("app2: services.wp.options.blogdescription", result[0])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
