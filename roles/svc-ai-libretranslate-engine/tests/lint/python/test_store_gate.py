from __future__ import annotations

import importlib
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VARIANTS

_unit = importlib.import_module(
    "roles.svc-ai-libretranslate-engine.tests.unit.python.test_store_gate"
)
ENGINE = _unit.ENGINE
SERVICE = _unit.SERVICE


class TestLibretranslateStoreGate(unittest.TestCase):
    def test_the_variants_keep_the_store_bake_and_task_paths_covered(self) -> None:
        path = PROJECT_ROOT / "roles" / ENGINE / ROLE_FILE_META_VARIANTS
        variants = [
            variant["services"][SERVICE]
            for variant in load_yaml_str(read_text(str(path)))
        ]
        self.assertEqual(
            {variant.get("model_store", True) for variant in variants}, {True, False}
        )
        self.assertEqual(
            {
                variant.get("loading_model")
                for variant in variants
                if variant.get("model_store") is False
            },
            {"build", "task"},
        )
        self.assertIn(
            "lazy",
            {
                variant.get("loading_model")
                for variant in variants
                if variant.get("model_store", True)
            },
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
