from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml

ROLE = PROJECT_ROOT / "roles" / "sys-svc-app-control"
TEMPLATE = ROLE / "templates" / "paused.html.j2"
SOURCE = load_yaml(ROLE / "files" / "paused_i18n.yml")


class TestPausedPage(unittest.TestCase):
    def test_the_page_reads_exactly_the_messages_of_the_catalogue_source(
        self,
    ) -> None:
        read = set(re.findall(r"\btexts\.(\w+)", read_text(str(TEMPLATE)))) - {"dir"}
        self.assertEqual(read, set(SOURCE))


if __name__ == "__main__":
    unittest.main()
