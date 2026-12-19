from __future__ import annotations

import importlib
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.docker.image.pin import is_digest
from utils.roles.mapping import ROLE_FILE_META_SERVICES

_unit = importlib.import_module("tests.unit.python.plugins.lookup.test_image")
_run = _unit._run


def _repository_tag_pins():
    for path in sorted((PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_SERVICES}")):
        for service, entry in (load_yaml_any(str(path)) or {}).items():
            if not isinstance(entry, dict):
                continue
            image, version = entry.get("image"), entry.get("version")
            if image and version and not is_digest(str(version)):
                yield path.parts[-3], str(service), str(image), str(version)


class TestImageLookupRepositoryPins(unittest.TestCase):
    def test_every_tag_pin_of_the_repository_renders_name_colon_version(self):
        pins = list(_repository_tag_pins())
        self.assertGreater(len(pins), 100)
        for role, service, image, version in pins:
            entry = {"image": image, "version": version}
            applications = {role: {"services": {service: entry}}}
            with self.subTest(role=role, service=service):
                self.assertEqual(
                    _run(role, service, applications=applications),
                    [f"{image.strip()}:{version.strip()}"],
                )


if __name__ == "__main__":
    unittest.main()
