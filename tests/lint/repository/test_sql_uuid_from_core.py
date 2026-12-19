from __future__ import annotations

import re
import unittest

from utils.cache.files import iter_non_ignored_files, read_text

from . import PROJECT_ROOT

_EXTENSION_UUID = re.compile(r"\buuid_generate_v[1-5]\s*\(", re.IGNORECASE)


class TestSqlUuidFromCore(unittest.TestCase):
    def test_role_sql_generates_uuids_without_an_extension(self) -> None:
        findings: list[str] = []
        for path in iter_non_ignored_files(extensions=(".sql", ".sql.j2")):
            rel = str(path).replace(f"{PROJECT_ROOT}/", "")
            if not rel.startswith("roles/"):
                continue
            for number, line in enumerate(read_text(str(path)).splitlines(), 1):
                if _EXTENSION_UUID.search(line):
                    findings.append(f"{rel}:{number}: use gen_random_uuid()")
        self.assertEqual(findings, [])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
