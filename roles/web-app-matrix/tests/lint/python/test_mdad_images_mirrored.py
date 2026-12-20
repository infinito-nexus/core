from __future__ import annotations

import importlib
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

_unit = importlib.import_module(
    "roles.web-app-matrix.tests.unit.python.test_mdad_images_mirrored"
)
_routed_images = _unit._routed_images
_SERVICES = PROJECT_ROOT / "roles" / "web-app-matrix" / ROLE_FILE_META_SERVICES


class TestMdadImagesMirrored(unittest.TestCase):
    def test_every_routed_image_is_a_mirror_only_entry(self) -> None:
        services = load_yaml(_SERVICES)
        for var, key in _routed_images().items():
            with self.subTest(var=var, key=key):
                entry = services.get(key)
                self.assertIsInstance(
                    entry,
                    dict,
                    f"{var} reads services.{key}, which meta/services.yml "
                    "does not declare",
                )
                self.assertIs(
                    entry.get("enabled"),
                    False,
                    f"services.{key} must stay mirror-only (enabled: false); "
                    "MDAD runs the container, not this role",
                )
                self.assertTrue(entry.get("image"), f"services.{key} has no image")
                self.assertTrue(entry.get("version"), f"services.{key} has no version")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
