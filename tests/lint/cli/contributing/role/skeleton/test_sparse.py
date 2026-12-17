from __future__ import annotations

import functools
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

SPARSE = PROJECT_ROOT / "cli" / "contributing" / "role" / "skeleton" / "sparse.txt"


@functools.cache
def _patterns() -> tuple[str, ...]:
    return tuple(
        line.strip() for line in read_text(str(SPARSE)).splitlines() if line.strip()
    )


class TestSparse(unittest.TestCase):
    def test_every_pattern_is_rooted(self):  # nocheck: test.text-presence -- sparse.txt is pattern data; checks the form of every parsed pattern the sparse copy relies on  # fmt: skip
        self.assertTrue(_patterns())
        self.assertEqual(
            [], [pattern for pattern in _patterns() if not pattern.startswith("/")]
        )


if __name__ == "__main__":
    unittest.main()
