# covers: roles/web-app-bridgy-fed/** tests/integration/infrastructure/kubernetes/_render.py plugins/lookup/image.py
"""The image the role builds never takes the name of the image it starts from."""

from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes import _render
from utils.cache.yaml import load_yaml_str

ROLE = "web-app-bridgy-fed"


class TestImageName(unittest.TestCase):
    def test_a_second_build_in_the_cluster_finds_the_base_it_names(self) -> None:
        _, _, result = _render.render((ROLE, 0))
        self.assertNotIn("error", result)
        service = load_yaml_str(result["text"])["services"]["bridgy-fed"]
        self.assertNotEqual(service["build"]["args"]["PY_BASE"], service["image"])


if __name__ == "__main__":
    unittest.main()
