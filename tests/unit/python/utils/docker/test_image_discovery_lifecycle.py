# covers: meta/categories.yml meta/distros.yml meta/lifecycle.yml roles/**
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from utils.docker.image.discovery import iter_declared_images, iter_role_images
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.roles.meta_lookup import services_lifecycle

SUPPORTED = """---
demo:
  image: libretranslate/libretranslate
  version: v1.9.6
  lifecycle: stable
helper:
  image: alpine
  version: "3.22"
"""

RETIRED = """---
demo:
  image: registry.example.com/demo/server
  version: "1.0.0"
  lifecycle: eol
client:
  image: registry.example.com/demo/client
  version: "1.0.0"
"""

DEPRECATED = """---
demo:
  image: odoo
  version: "18.0"
  lifecycle: deprecated
"""

UNFINISHED = """---
demo:
  image: libretranslate/libretranslate
  version: v1.9.6
  lifecycle: pre-alpha
"""

UNSTAGED = """---
demo:
  image: libretranslate/libretranslate
  version: v1.9.6
"""


class TestImageDiscoveryLifecycle(unittest.TestCase):
    def _images(
        self, services_yaml: str, *, relative: bool = False, declared: bool = False
    ) -> set[str]:
        """Discover the images of one role written into a temporary repository.

        Args:
            services_yaml: the role's ``meta/services.yml``.
            relative: pass the repository root relative to the working directory.
            declared: read the images of roles that are not scanned as well.
        """
        with tempfile.TemporaryDirectory() as tmp:
            services = Path(tmp) / "roles" / "web-app-demo" / ROLE_FILE_META_SERVICES
            services.parent.mkdir(parents=True)
            services.write_text(services_yaml, encoding="utf-8")
            root = Path(os.path.relpath(tmp)) if relative else Path(tmp)
            images = iter_declared_images if declared else iter_role_images
            return {ref.service for ref in images(root)}

    def test_a_supported_role_yields_every_service(self) -> None:
        self.assertEqual({"demo", "helper"}, self._images(SUPPORTED))

    def test_a_pre_alpha_role_yields_its_images(self) -> None:
        self.assertEqual({"demo"}, self._images(UNFINISHED))

    def test_the_declared_images_hold_those_of_a_retired_role(self) -> None:
        self.assertEqual({"demo", "client"}, self._images(RETIRED, declared=True))

    def test_a_retired_role_yields_none_of_its_services(self) -> None:
        """Its upstream may withdraw the images; no deploy can reach them."""
        self.assertEqual(set(), self._images(RETIRED))

    def test_a_deprecated_role_yields_none_of_its_services(self) -> None:
        self.assertEqual(set(), self._images(DEPRECATED))

    def test_the_sibling_of_a_retired_service_goes_with_it(self) -> None:
        """Only the primary entry carries the stage, and it speaks for the role."""
        self.assertNotIn("client", self._images(RETIRED))

    def test_a_role_that_names_no_stage_is_kept(self) -> None:
        self.assertEqual({"demo"}, self._images(UNSTAGED))

    def test_a_relative_root_still_leaves_a_retired_role_out(self) -> None:
        self.assertEqual(set(), self._images(RETIRED, relative=True))


class TestRoleLifecycle(unittest.TestCase):
    def test_it_reads_the_entry_that_carries_the_field(self) -> None:
        self.assertEqual(
            "eol", services_lifecycle({"a": {"image": "x"}, "b": {"lifecycle": "eol"}})
        )

    def test_it_is_empty_when_no_entry_carries_one(self) -> None:
        self.assertEqual("", services_lifecycle({"a": {"image": "x"}}))

    def test_a_non_mapping_entry_does_not_break_it(self) -> None:
        self.assertEqual("", services_lifecycle({"a": "scalar"}))


if __name__ == "__main__":
    unittest.main()
