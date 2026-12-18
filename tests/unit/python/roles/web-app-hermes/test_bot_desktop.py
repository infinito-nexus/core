from __future__ import annotations

import re
import unittest
from pathlib import Path


SERVICES = Path(__file__).parents[5] / "roles/web-app-hermes/meta/services.yml"


class TestHermesDesktopImage(unittest.TestCase):
    def test_gateway_placement_uses_the_desktop_image_and_release_line(self) -> None:
        text = SERVICES.read_text()
        self.assertRegex(text, r"image: nousresearch/hermes-agent\n  version: \"v1\.0\.6-desktop\"\n  follow: stable-desktop")
        self.assertRegex(text, r'image_tag: \"v1\.0\.6-desktop\"')


if __name__ == "__main__":
    unittest.main()
