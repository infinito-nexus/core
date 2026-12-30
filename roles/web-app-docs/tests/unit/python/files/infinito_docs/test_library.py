from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import PROJECT_ROOT

_TOOLING = str(PROJECT_ROOT / "roles" / "web-app-docs" / "files" / "python")
if _TOOLING not in sys.path:
    sys.path.insert(0, _TOOLING)

library = importlib.import_module("infinito_docs.library")


class TestBeforeTheFirstFetch(unittest.TestCase):
    def test_latest_is_offered_as_fetching_and_nothing_is_queued(self) -> None:
        with TemporaryDirectory() as td:
            shelf = library.Library("unused", Path(td), 1, Path(td), Path(td) / "none")

            shelf.request("latest")

            self.assertEqual(shelf.versions(), ["latest"])
            (entry,) = shelf.status()
            self.assertEqual(
                (entry["name"], entry["state"], entry["phase"]),
                ("latest", "queued", "fetching"),
            )
            self.assertIsNone(shelf.next_queued())


class TestOutdated(unittest.TestCase):
    BUILT = "a" * 64
    STAGED = "b" * 64

    def _shelf(self, td, built, staged):
        shelf = library.Library("unused", Path(td), 1, Path(td), Path(td) / "snapshot")
        patch.object(shelf, "refs", lambda: ("head", ())).start()
        patch.object(shelf, "servable", lambda version: True).start()
        patch.object(shelf, "built_ref", lambda version: built).start()
        patch.object(shelf, "snapshot_ref", lambda: staged).start()
        patch.object(shelf, "_language_index_is_current", lambda version: True).start()
        self.addCleanup(patch.stopall)
        return shelf

    def test_a_deployed_build_of_an_older_snapshot_is_outdated(self) -> None:
        with TemporaryDirectory() as td:
            shelf = self._shelf(td, self.BUILT, self.STAGED)

            self.assertTrue(shelf.outdated("deployed"))

    def test_a_deployed_build_of_the_staged_snapshot_is_not(self) -> None:
        with TemporaryDirectory() as td:
            shelf = self._shelf(td, self.BUILT, self.BUILT)

            self.assertFalse(shelf.outdated("deployed"))

    def test_latest_may_serve_its_previous_build_while_rebuilding(self) -> None:
        with TemporaryDirectory() as td:
            shelf = self._shelf(td, self.BUILT, self.STAGED)

            self.assertFalse(shelf.outdated("latest"))


if __name__ == "__main__":
    unittest.main()
