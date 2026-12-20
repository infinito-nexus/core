from __future__ import annotations

import os
import re
import unittest

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import (
    ROLE_FILE_META_FORMS,
    ROLE_FILE_META_VARIANTS,
    ROLE_FILE_VARS_MAIN,
)

ROLE = PROJECT_ROOT / "roles/web-app-espocrm"
SPECS = ROLE / "tests/e2e/playwright"
ENFORCED = ("services", "espocrm", "login", "method", "2fa", "enforced")
SETTINGS_WRITE = re.compile(r'"(?:PUT|PATCH)",\s*"Settings",\s*\{([^}]*)\}')
SETTING_NAME = re.compile(r'data-name="(\w+)"')


def _forms() -> dict:
    return load_yaml_any(str(ROLE / ROLE_FILE_META_FORMS), default_if_missing={})


def _tasks() -> list[dict]:
    return load_yaml_any(str(ROLE / "tasks/02_manager_ops.yml"), default_if_missing=[])


def _position(fragment: str) -> int:
    return next(i for i, task in enumerate(_tasks()) if fragment in task["name"])


def _managed_settings() -> set[str]:
    return {
        name
        for block in _forms().values()
        for spec in block["fields"].values()
        for name in SETTING_NAME.findall(spec["selector"])
    }


def _specs() -> list[str]:
    root = str(SPECS) + os.sep
    files = iter_project_files(extensions=(".js",))
    return sorted(path for path in files if path.startswith(root))


def _locked_writes(text: str, names: set[str]) -> set[str]:
    """The managed settings a spec sends through the settings API.

    Args:
        text: the source of a Playwright spec.
        names: the settings the lock makes read only.
    """
    return {
        name
        for body in SETTINGS_WRITE.findall(text)
        for name in re.findall(r"\w+", body)
        if name in names
    }


def _dig(node: object, *path: str) -> object:
    for key in path:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


class TestSink(unittest.TestCase):
    def test_each_sink_reads_only_its_own_form(self):
        variables = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
        for form, block in _forms().items():
            with self.subTest(form=form):
                self.assertEqual(
                    f"{{{{ lookup('form_values', application_id, '{form}') }}}}",
                    variables[block["sinks"][0]],
                )


class TestEnrollmentSpec(unittest.TestCase):
    def test_no_spec_writes_a_setting_the_lock_drops(self):
        specs = _specs()
        names = _managed_settings()
        self.assertTrue(specs)
        for spec in specs:
            with self.subTest(spec=spec):
                self.assertEqual(set(), _locked_writes(read_text(spec), names))

    def test_a_spec_that_forces_the_second_factor_through_the_api_is_caught(self):
        names = _managed_settings()
        name = min(names)
        self.assertEqual(
            {name},
            _locked_writes(
                f'adminApi(request, "PUT", "Settings", {{ {name}: true }});', names
            ),
        )

    def test_a_native_variant_keeps_the_enforcement_for_the_spec(self):
        variants = load_yaml_any(
            str(ROLE / ROLE_FILE_META_VARIANTS), default_if_missing=[]
        )
        native = [
            entry
            for entry in variants
            if _dig(entry, "services", "sso", "enabled") is False
            and _dig(entry, "services", "ldap", "enabled") is False
        ]
        self.assertTrue(native)
        self.assertIn(True, [_dig(entry, *ENFORCED) for entry in native])


class TestConverge(unittest.TestCase):
    def test_the_drift_report_runs_between_the_read_and_the_write(self):
        self.assertLess(_position("Read the stored"), _position("Report the managed"))
        self.assertLess(_position("Report the managed"), _position("Write the EspoCRM"))
        self.assertLess(_position("Write the EspoCRM"), _position("Lock the managed"))


if __name__ == "__main__":
    unittest.main()
