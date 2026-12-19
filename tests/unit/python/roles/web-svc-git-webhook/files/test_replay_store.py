import sqlite3
import tempfile
import unittest
from pathlib import Path

from ._receiver import SQL, replay_store


class TestStatements(unittest.TestCase):
    def test_every_statement_is_named_and_unterminated(self):
        self.assertTrue(SQL)
        for name, sql in SQL.items():
            self.assertFalse(sql.endswith(";"), name)


class TestDeliveryStore(unittest.TestCase):
    def store(self, tmp):
        return replay_store.DeliveryStore(str(Path(tmp) / "s.sqlite"), 100, SQL)

    def test_second_delivery_with_same_id_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self.store(tmp)
            self.assertTrue(store.first_time("a", "x", 1000))
            self.assertFalse(store.first_time("a", "y", 1001))

    def test_same_body_under_a_new_id_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self.store(tmp)
            self.assertTrue(store.first_time("a", "x", 1000))
            self.assertFalse(store.first_time("b", "x", 1001))
            self.assertTrue(store.first_time("b", "y", 1002))

    def test_id_is_forgotten_after_the_keep_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self.store(tmp)
            self.assertTrue(store.first_time("a", "x", 1000))
            self.assertTrue(store.first_time("a", "x", 1200))

    def test_a_state_file_from_before_body_digests_is_upgraded(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = sqlite3.connect(str(Path(tmp) / "s.sqlite"))
            old.execute(SQL["create_seen"])
            old.execute(SQL["remember_seen"], ("a", 1000))
            old.commit()
            old.close()
            store = self.store(tmp)
            self.assertFalse(store.first_time("a", "x", 1001))
            self.assertTrue(store.first_time("b", "x", 1002))


if __name__ == "__main__":
    unittest.main()
