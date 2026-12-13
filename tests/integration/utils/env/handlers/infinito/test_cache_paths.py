from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.env.builder import build_env
from utils.env.handlers.infinito.cache import paths as handler
from utils.env.handlers.infinito.tools.idle import STAMP_DIR_KEY
from utils.env.handlers.infinito.tools.models import KEY as MODELS_KEY
from utils.env.parser import parse_static_env_with_comments

_unit = importlib.import_module(
    "tests.unit.python.utils.env.handlers.infinito.test_cache_paths"
)

KEY = _unit.KEY
DEFAULT_ENV = _unit.DEFAULT_ENV


@patch.dict(
    os.environ,
    {handler.BASE_KEY: "", **{key: "" for key, _legs, _comment in handler.ENTRIES}},
    clear=False,
)
class TestExportedCacheBase(unittest.TestCase):
    def test_every_cache_path_follows_the_base_through_the_whole_build(self) -> None:
        static, comments = parse_static_env_with_comments(DEFAULT_ENV)
        derived = (MODELS_KEY, STAMP_DIR_KEY)
        exported = {handler.BASE_KEY: "/mnt/cache", **dict.fromkeys(derived, "")}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, exported):
            values = build_env(static, Path(tmp), comments=comments).values
        for key in (*(key for key, _legs, _note in handler.ENTRIES), *derived):
            with self.subTest(key=key):
                self.assertTrue(Path(values[key]).is_relative_to("/mnt/cache"))

    def _built_with_custom(self, custom: str) -> dict[str, str]:
        """Args:
            custom: the checkout's custom.env text; nothing is exported.

        Returns:
            The values ``make dotenv`` writes into .env.
        """
        static, comments = parse_static_env_with_comments(DEFAULT_ENV)
        derived = (MODELS_KEY, STAMP_DIR_KEY)
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, dict.fromkeys(derived, "")),
        ):
            (Path(tmp) / "custom.env").write_text(custom, encoding="utf-8")
            return build_env(static, Path(tmp), comments=comments).values

    def test_a_custom_env_base_moves_every_cache_path_with_it(self) -> None:
        values = self._built_with_custom(f"{handler.BASE_KEY}=/mnt/cache\n")
        legs = (*(key for key, _legs, _note in handler.ENTRIES), MODELS_KEY)
        self.assertEqual(values[handler.BASE_KEY], "/mnt/cache")
        for key in (*legs, STAMP_DIR_KEY):
            with self.subTest(key=key):
                self.assertTrue(Path(values[key]).is_relative_to("/mnt/cache"))

    def test_a_custom_env_leg_still_wins_over_its_custom_env_base(self) -> None:
        values = self._built_with_custom(
            f"{handler.BASE_KEY}=/mnt/cache\n{KEY}=/srv/shared\n"
        )
        self.assertEqual(
            [values[handler.BASE_KEY], values[KEY]], ["/mnt/cache", "/srv/shared"]
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
