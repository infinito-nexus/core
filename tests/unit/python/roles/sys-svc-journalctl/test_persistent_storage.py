from __future__ import annotations

import unittest

from .templates.test_journald_conf import journal_section


class TestPersistentStorage(unittest.TestCase):
    def test_the_template_asks_for_persistent_storage(self):
        self.assertEqual(journal_section()["Storage"], "persistent")


if __name__ == "__main__":
    unittest.main()
