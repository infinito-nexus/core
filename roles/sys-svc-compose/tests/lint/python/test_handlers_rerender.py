import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

HANDLERS = PROJECT_ROOT / "roles" / "sys-svc-compose" / "handlers" / "compose.yml"
REHASH_TASKS = "roles/sys-svc-compose/tasks/utils/rehash_configs.yml"


class TestComposeHashesUpdatedAtFlush(unittest.TestCase):
    def setUp(self):
        self.handlers = load_yaml_any(str(HANDLERS))

    def indexes_of(self, predicate):
        return [
            index for index, handler in enumerate(self.handlers) if predicate(handler)
        ]

    def index_of(self, predicate):
        matches = self.indexes_of(predicate)
        self.assertEqual(len(matches), 1, matches)
        return matches[0]

    def rehash_index(self):
        return self.index_of(
            lambda h: REHASH_TASKS in str(h.get("ansible.builtin.include_tasks", ""))
        )

    def compose_up_indexes(self):
        ups = self.indexes_of(
            lambda h: "compose up" in str(h.get("ansible.builtin.shell", ""))
        )
        self.assertTrue(ups)
        return ups

    def test_hashes_are_updated_before_compose_pull_and_every_up(self):
        pull = self.index_of(
            lambda h: (
                "pull.py" in str(h.get("ansible.builtin.script", {}).get("cmd", ""))
            )
        )
        self.assertLess(self.rehash_index(), pull)
        for up in self.compose_up_indexes():
            with self.subTest(handler=self.handlers[up]["name"]):
                self.assertLess(self.rehash_index(), up)

    def test_rehash_listens_wherever_a_compose_up_listens(self):
        topics = {
            topic
            for up in self.compose_up_indexes()
            for topic in self.handlers[up]["listen"]
        }
        self.assertEqual(set(self.handlers[self.rehash_index()]["listen"]), topics)

    def test_no_handler_renders_a_role_template(self):
        for handler in self.handlers:
            self.assertNotIn("stack_host_template", handler, handler.get("name"))
            self.assertNotIn("ansible.builtin.template", handler, handler.get("name"))
            self.assertNotIn("template", handler, handler.get("name"))


if __name__ == "__main__":
    unittest.main()
