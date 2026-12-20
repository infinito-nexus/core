from __future__ import annotations

import importlib
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

_unit = importlib.import_module(
    "roles.web-app-weblate.tests.unit.python.files.test_settings_override"
)
ROLE = _unit.ROLE
UPSTREAM_LOADER_TARGET = "/app/data/settings-override.py"


class TestOverrideMounts(unittest.TestCase):
    def test_one_entry_alone_mounts_the_file_upstream_execs(self) -> None:
        volumes = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_VOLUMES)))
        self.assertEqual(
            [
                key
                for key, entry in volumes.items()
                if any(
                    mount["target"] == UPSTREAM_LOADER_TARGET
                    for mount in entry["mounts"]
                )
            ],
            ["settings_override"],
        )


if __name__ == "__main__":
    unittest.main()
