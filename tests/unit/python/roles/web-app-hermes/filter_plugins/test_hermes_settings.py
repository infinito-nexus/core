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

CHARTER_ON = {
    "enabled": True,
    "repository": "https://git.example/charter.git",
    "branch": "main",
    "path": "inner",
}


class TestCharterRefusals(unittest.TestCase):
    def test_a_complete_charter_passes(self) -> None:
        self.assertEqual([], SETTINGS.hermes_charter_refusals(CHARTER_ON))

    def test_an_enabled_charter_without_a_source_setting_is_refused(self) -> None:
        for key in ("repository", "branch", "path"):
            with self.subTest(key=key):
                [refusal] = SETTINGS.hermes_charter_refusals({**CHARTER_ON, key: ""})
                self.assertIn(f"services.hermes.charter.{key}", refusal)

    def test_a_disabled_charter_needs_no_repository(self) -> None:
        charter = {**CHARTER_ON, "enabled": False, "repository": ""}
        self.assertEqual([], SETTINGS.hermes_charter_refusals(charter))


class TestBotDesktopRefusals(unittest.TestCase):
    def test_every_hermes_placement_passes(self) -> None:
        for placement in ("auto", "terminal", "gateway"):
            with self.subTest(placement=placement):
                self.assertEqual([], SETTINGS.hermes_bot_desktop_refusals(placement))

    def test_any_other_placement_is_refused_naming_the_accepted_ones(self) -> None:
        for placement in ("", "host", "Gateway"):
            with self.subTest(placement=placement):
                [refusal] = SETTINGS.hermes_bot_desktop_refusals(placement)
                self.assertIn("services.hermes.bot_desktop.placement", refusal)
                self.assertIn("gateway", refusal)


if __name__ == "__main__":
    unittest.main()
