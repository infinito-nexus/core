from __future__ import annotations

import importlib
import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_FORMS

_unit = importlib.import_module(
    "roles.web-app-mattermost.tests.unit.python.test_managed_settings"
)
_fields = _unit._fields

ROLE = PROJECT_ROOT / "roles" / "web-app-mattermost"
FORMS = ROLE / ROLE_FILE_META_FORMS
ENV = ROLE / "templates" / "env.j2"
STATIC_ASSIGNMENT = re.compile(r"^(MM_[A-Z0-9_]+)=", re.MULTILINE)


class TestTheEnvFileCarriesTheSettingsForm(unittest.TestCase):
    def test_every_switch_maps_to_the_string_the_env_file_holds(self) -> None:
        for field, spec in _fields().items():
            if spec["type"] == "checkbox":
                with self.subTest(field=field):
                    self.assertTrue(spec.get("map"))
                    for value in spec["map"].values():
                        self.assertIn(value, ("true", "false"))

    def test_no_managed_setting_is_also_written_outside_the_form(self) -> None:
        static = set(STATIC_ASSIGNMENT.findall(read_text(str(ENV))))
        fields = load_yaml_any(str(FORMS))["settings"]["fields"]
        self.assertTrue(static)
        self.assertEqual(set(), static & {field.upper() for field in fields})


if __name__ == "__main__":
    unittest.main()
