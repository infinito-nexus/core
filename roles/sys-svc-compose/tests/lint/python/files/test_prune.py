import unittest

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_HANDLERS_MAIN

HANDLERS = DataLoader().load_from_file(
    str(PROJECT_ROOT / "roles/sys-svc-compose" / ROLE_FILE_HANDLERS_MAIN),
    trusted_as_template=True,
)
PRUNE_HANDLER = next(h for h in HANDLERS if "ansible.builtin.script" in h)
RECORD_HANDLER = next(h for h in HANDLERS if "ansible.builtin.set_fact" in h)


class TestPruneScript(unittest.TestCase):
    def test_record_handler_follows_the_prune_on_its_topics(self):
        self.assertLess(HANDLERS.index(PRUNE_HANDLER), HANDLERS.index(RECORD_HANDLER))
        self.assertEqual(RECORD_HANDLER["listen"], PRUNE_HANDLER["listen"])


if __name__ == "__main__":
    unittest.main()
