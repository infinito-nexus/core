import os
import re
import unittest

import yaml

from utils.cache.files import iter_project_files
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.topics import CONFIG_TOPICS
from utils.roles.mapping import ROLE_FILE_META_VARIANTS

from . import PROJECT_ROOT

_CLEARED_TOPIC = re.compile(
    rf"^\[\d+\]\.services\.[^.]+\.(?:{'|'.join(sorted(CONFIG_TOPICS))})$"
)
_DROPPED_MODEL = re.compile(r"^\[\d+\]\.models\.[^.]+$")


def _variant_clears(path: str) -> bool:
    """
    Args:
        path: the dotted path of a None value inside ``meta/variants.yml``.

    Returns:
        Whether the None clears a service topic or drops a whole model.
    """
    return bool(_CLEARED_TOPIC.match(path) or _DROPPED_MODEL.match(path))


def find_none_values(data, prefix=None):
    """
    Recursively find keys with None values in a nested dict or list.
    Returns a list of (path, value) tuples where value is None.
    """
    errors = []
    if prefix is None:
        prefix = []

    if isinstance(data, dict):
        for key, value in data.items():
            path = [*prefix, str(key)]
            if value is None:
                errors.append((".".join(path), value))
            elif isinstance(value, (dict, list)):
                errors.extend(find_none_values(value, path))
    elif isinstance(data, list):
        for idx, item in enumerate(data):
            path = [*prefix, f"[{idx}]"]
            if item is None:
                errors.append((".".join(path), item))
            elif isinstance(item, (dict, list)):
                errors.extend(find_none_values(item, path))

    return errors


class TestConfigurationNoNone(unittest.TestCase):
    def test_configuration_files_have_no_none_values(self):
        roles_root = str(PROJECT_ROOT / "roles")
        roles_prefix = roles_root + os.sep
        meta_segment = os.sep + "meta" + os.sep
        files = [
            p
            for p in iter_project_files(extensions=(".yml",))
            if p.startswith(roles_prefix)
            and meta_segment in p[len(roles_prefix) :]
            and p[len(roles_prefix) :].count(os.sep) == 2
        ]
        self.assertTrue(files, f"No roles/*/meta/*.yml files found under {roles_root}")

        all_errors = []
        for filepath in files:
            try:
                data = load_yaml_any(filepath)
            except yaml.YAMLError as e:
                self.fail(f"Failed to parse YAML in {filepath}: {e}")
            is_variants = filepath.endswith(ROLE_FILE_META_VARIANTS)
            errors = find_none_values(data)
            for path, _value in errors:
                if is_variants and _variant_clears(path):
                    continue
                all_errors.append(f"{filepath}: Key '{path}' is None")

        if all_errors:
            self.fail(
                "None values found in configuration files:\n" + "\n".join(all_errors)
            )

    def test_a_variant_drops_a_whole_model_but_no_model_field(self) -> None:
        variant = [{"models": {"m": None, "n": {"alias": None}}}]
        [(dropped, _), (field, _)] = find_none_values(variant)
        self.assertTrue(_variant_clears(dropped))
        self.assertFalse(_variant_clears(field))


if __name__ == "__main__":
    unittest.main()
