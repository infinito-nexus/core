from __future__ import annotations

import importlib.util
import unittest

from utils.cache.files import PROJECT_ROOT

_SPEC = importlib.util.spec_from_file_location(
    "hermes_settings",
    PROJECT_ROOT / "roles/web-app-hermes/filter_plugins/hermes_settings.py",
)
SETTINGS = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(SETTINGS)


class TestBotDesktopRefusals(unittest.TestCase):
    def test_every_hermes_location_passes(self) -> None:
        for location in ("auto", "terminal", "gateway"):
            with self.subTest(location=location):
                self.assertEqual([], SETTINGS.hermes_bot_desktop_refusals(location))

    def test_any_other_location_is_refused_naming_the_accepted_ones(self) -> None:
        for location in ("", "host", "Gateway"):
            with self.subTest(location=location):
                [refusal] = SETTINGS.hermes_bot_desktop_refusals(location)
                self.assertIn("services.hermes.bot_desktop.location", refusal)
                self.assertIn("gateway", refusal)


if __name__ == "__main__":
    unittest.main()
