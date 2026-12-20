from __future__ import annotations

import importlib
import unittest
import unittest.mock
from pathlib import Path

from utils.cache.files import iter_project_files

_unit = importlib.import_module(
    "roles.web-app-openpost.tests.unit.python.files.crossposter.test_store"
)
SQL_SOURCE = _unit.SQL_SOURCE
store = _unit.store


class TestQueries(unittest.TestCase):
    def setUp(self) -> None:
        patcher = unittest.mock.patch.object(store, "SQL_DIR", SQL_SOURCE)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_every_query_has_one_file_and_every_file_a_query(self) -> None:
        statements = (Path(path) for path in iter_project_files(extensions=(".sql",)))
        self.assertEqual(
            sorted(
                path.relative_to(SQL_SOURCE).with_suffix("").as_posix()
                for path in statements
                if path.is_relative_to(SQL_SOURCE)
            ),
            sorted(store.QUERIES),
        )


if __name__ == "__main__":
    unittest.main()
