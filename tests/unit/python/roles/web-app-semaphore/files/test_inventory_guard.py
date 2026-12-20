from __future__ import annotations

import io
import json
import unittest
from importlib.util import module_from_spec, spec_from_file_location

from . import PROJECT_ROOT

GUARD = PROJECT_ROOT / "roles/web-app-semaphore/files/python/inventory_guard.py"
SECRET = "s3cr3t-{{-value"
PLAIN = {
    "_meta": {
        "hostvars": {
            "203.0.113.10": {
                "ansible_user": "admin",
                "users": {"admin": {"authorized_keys": ["ssh-ed25519 AAAA"]}},
                "ports": [22, 443],
                "enabled": True,
            }
        }
    },
    "all": {"children": ["ungrouped"]},
}


def load():
    """Returns:
    The loaded ``inventory_guard`` module.
    """
    spec = spec_from_file_location("inventory_guard", str(GUARD))
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class InventoryGuardTests(unittest.TestCase):
    def setUp(self):
        self.mod = load()

    def guarded(self, inventory):
        """Args:
        inventory: the inventory as ``ansible-inventory --list`` prints it.

        Returns:
            ``(exit code, stderr)`` of the guard against the real core tree.
        """
        stderr = io.StringIO()
        code = self.mod.main(io.StringIO(json.dumps(inventory)), stderr, PROJECT_ROOT)
        return code, stderr.getvalue()

    def test_an_inventory_without_jinja_or_core_settings_passes(self):
        self.assertEqual(self.mod.templates(PLAIN), [])
        self.assertEqual(self.guarded(PLAIN), (0, ""))

    def test_a_variable_shadowing_a_core_setting_is_named(self):
        settings = self.mod.core_settings(PROJECT_ROOT)
        self.assertIn("STACK_HOST", settings)
        self.assertIn("MASK_CREDENTIALS_IN_LOGS", settings)
        host = PLAIN["_meta"]["hostvars"]["203.0.113.10"]
        for name, value in (
            ("STACK_HOST", "localhost"),
            ("MASK_CREDENTIALS_IN_LOGS", False),
        ):
            with self.subTest(name):
                inventory = {
                    **PLAIN,
                    "_meta": {"hostvars": {"203.0.113.10": {**host, name: value}}},
                }
                code, stderr = self.guarded(inventory)
                self.assertEqual(code, 1)
                self.assertIn(
                    f"_meta.hostvars.203.0.113.10.{name} shadows a core setting", stderr
                )
        with self.subTest("group vars"):
            code, stderr = self.guarded(
                {
                    **PLAIN,
                    "workspace": {"hosts": [], "vars": {"STACK_HOST": "localhost"}},
                }
            )
            self.assertEqual(code, 1)
            self.assertIn("workspace.vars.STACK_HOST shadows a core setting", stderr)

    def test_the_inventory_settings_pass_although_they_are_core_settings(self):
        settings = self.mod.core_settings(PROJECT_ROOT)
        self.assertLessEqual(self.mod.INVENTORY_SETTINGS, settings)
        host = PLAIN["_meta"]["hostvars"]["203.0.113.10"]
        inventory = {
            "_meta": {
                "hostvars": {
                    "203.0.113.10": {
                        **host,
                        "DOMAIN_PRIMARY": "shop.example.org",
                        "TLS_ENABLED": True,
                        "TLS_MODE": "self_signed",
                    }
                }
            },
            "all": {"children": ["ungrouped"], "vars": {"DEPLOYMENT_MODE": "swarm"}},
        }
        self.assertEqual(self.guarded(inventory), (0, ""))

    def test_every_jinja_marker_is_named_by_its_place_never_by_its_value(self):
        host = PLAIN["_meta"]["hostvars"]["203.0.113.10"]
        cases = {
            "{{": ({**host, "x": "{{ lookup('pipe', 'id') }}"}, "x"),
            "{%": ({**host, "x": "{% if true %}y{% endif %}"}, "x"),
            "{#": ({**host, "x": "{# note #}"}, "x"),
            "nested": (
                {**host, "users": {"admin": {"password": SECRET}}},
                "users.admin.password",
            ),
            "list": ({**host, "ports": [22, "{{ 2 }}"]}, "ports[1]"),
            "key": ({**host, "{{ k }}": 1}, "key '{{ k }}'"),
        }
        for case, (variables, place) in cases.items():
            with self.subTest(case):
                inventory = {
                    **PLAIN,
                    "_meta": {"hostvars": {"203.0.113.10": variables}},
                }
                found = self.mod.templates(inventory)
                self.assertEqual(len(found), 1, found)
                self.assertIn(place, found[0])
                code, stderr = self.guarded(inventory)
                self.assertEqual(code, 1)
                self.assertIn("inventory_guard.py:", stderr)
                self.assertNotIn(SECRET, stderr)

    def test_main_refuses_no_json_and_no_mapping(self):
        for stdin, reason in (
            ("{", "no JSON"),
            ("null", "no mapping"),
            ("[]", "no mapping"),
        ):
            with self.subTest(stdin=stdin):
                stderr = io.StringIO()
                self.assertEqual(
                    self.mod.main(io.StringIO(stdin), stderr, PROJECT_ROOT), 1
                )
                self.assertIn(reason, stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
