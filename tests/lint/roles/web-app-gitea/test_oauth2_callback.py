from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-gitea.test_oauth2_callback"
)
LEGACY_SOURCE_NAME = _unit.LEGACY_SOURCE_NAME
source_name = _unit.source_name
PROVIDER_COLUMN_WIDTH = 25


class TestGiteaOAuth2Callback(unittest.TestCase):
    def test_the_source_name_fits_the_provider_column(self) -> None:
        self.assertLessEqual(len(source_name()), PROVIDER_COLUMN_WIDTH)
        self.assertGreater(len(LEGACY_SOURCE_NAME), PROVIDER_COLUMN_WIDTH)


if __name__ == "__main__":
    unittest.main()
