from __future__ import annotations

import importlib
import os
import unittest
from unittest.mock import patch

from utils.env.builder import build_env
from utils.env.handlers.infinito.cache import conf as handler
from utils.env.handlers.infinito.cache import pin as pin_handler

_unit = importlib.import_module(
    "tests.unit.python.utils.env.handlers.infinito.test_cache_conf"
)


class TestApply(unittest.TestCase):
    setUp = _unit.TestApply.setUp

    @patch.dict(
        os.environ,
        {handler.KEY: "", pin_handler.KEY: "", pin_handler.ROOT_KEY: ""},
        clear=False,
    )
    def test_a_custom_env_pin_root_moves_the_map_with_the_checkouts(self) -> None:
        checkout = self.root / "checkout"
        checkout.mkdir()
        custom_root = self.root / "custom" / "cache"
        (checkout / "custom.env").write_text(
            f"{pin_handler.ROOT_KEY}={custom_root}\n", encoding="utf-8"
        )
        with (
            patch.dict(os.environ, {"XDG_DATA_HOME": str(self.root / "data")}),
            patch("utils.env.builder.detect_gha_act", return_value=(False, False)),
            patch("utils.env.handlers.infinito.inventory.run_helper", return_value=""),
        ):
            eb = build_env({"INFINITO_DISTRO": "debian"}, repo_root=checkout)

        self.assertEqual(eb.values[pin_handler.ROOT_KEY], str(custom_root))
        self.assertEqual(eb.values[handler.KEY], str(custom_root / "upstreams.conf"))


if __name__ == "__main__":
    unittest.main()
