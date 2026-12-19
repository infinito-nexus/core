from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.env.builder import build_env
from utils.env.handlers.infinito import ip_range as handler


class TestFinalize(unittest.TestCase):
    def test_build_env_derives_it_from_the_subnet_custom_env_pins(self) -> None:
        clean = {k: v for k, v in os.environ.items() if not k.startswith("INFINITO_")}
        with tempfile.TemporaryDirectory() as tmp:
            repo_root = Path(tmp)
            (repo_root / "custom.env").write_text(
                "INFINITO_SUBNET=172.30.9.0/24\n", encoding="utf-8"
            )
            with (
                patch.dict(os.environ, clean, clear=True),
                patch("utils.env.builder.detect_gha_act", return_value=(False, False)),
                patch(
                    "utils.env.handlers.infinito.inventory.run_helper",
                    return_value="",
                ),
            ):
                eb = build_env(
                    {"INFINITO_DISTRO": "debian", handler.SUBNET_KEY: "172.30.0.0/24"},
                    repo_root,
                )
        self.assertEqual(eb.values[handler.SUBNET_KEY], "172.30.9.0/24")
        self.assertEqual(eb.values[handler.KEY], "172.30.9.128/25")


if __name__ == "__main__":
    unittest.main()
