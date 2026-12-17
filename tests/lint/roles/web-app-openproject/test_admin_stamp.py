from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

QUERY = (
    PROJECT_ROOT
    / "roles"
    / "web-app-openproject"
    / "files"
    / "sql"
    / "select"
    / "admin-state.sql"
)


class TestQuery(unittest.TestCase):
    def test_the_query_returns_hashes_not_secrets(self):  # nocheck: test.text-presence -- lint: every secret column of the query is md5-wrapped  # fmt: skip
        sql = read_text(str(QUERY))
        secrets = [
            match
            for match in re.finditer(r"(\w+)\.(hashed_password|value)\b", sql)
            if match.group(1) != "candidate"
        ]
        self.assertTrue(secrets)
        for match in secrets:
            with self.subTest(column=match.group(0)):
                self.assertEqual(sql[match.start() - 4 : match.start()], "md5(")


if __name__ == "__main__":
    unittest.main()
