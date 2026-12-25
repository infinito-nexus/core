from __future__ import annotations

import importlib
import unittest

from utils.cache.files import read_text

_unit = importlib.import_module(
    "roles.web-app-wordpress.tests.unit.python.test_profile_lock_fields"
)
LOCKABLE = _unit.LOCKABLE
MAPPER = _unit.MAPPER
_input_by_key = _unit._input_by_key


class TestProfileLockFields(unittest.TestCase):
    def test_every_lockable_entry_parses(self):
        source = LOCKABLE.search(read_text(str(MAPPER))).group(1)
        self.assertEqual(
            source.count("=> array("), len(_input_by_key()), "unparsed entry"
        )


if __name__ == "__main__":
    unittest.main()
