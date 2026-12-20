from __future__ import annotations

import importlib
import sys
import unittest

from . import PROJECT_ROOT

_TOOLING = str(PROJECT_ROOT / "roles" / "web-svc-api" / "files" / "python")
if _TOOLING not in sys.path:
    sys.path.insert(0, _TOOLING)

i18n = importlib.import_module("infinito_api.i18n")


class TestAccepted(unittest.TestCase):
    def test_primary_subtags_are_ranked_by_quality_then_order(self) -> None:
        self.assertEqual(
            i18n.accepted("fr-CH, fr;q=0.9, de-DE;q=0.95, *;q=0.5, xx;q=0"),
            ["fr", "de", "fr"],
        )
        self.assertEqual(i18n.accepted("en;q=broken, de"), ["de"])
        self.assertEqual(i18n.accepted(None), [])


if __name__ == "__main__":
    unittest.main()
