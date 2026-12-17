import unittest

import jinja2

from utils import PROJECT_ROOT
from utils.cache.files import read_text

TEMPLATE = PROJECT_ROOT / "roles" / "sys-svc-wazuh-agent" / "templates" / "logrotate.j2"
SETTINGS = {"frequency": "daily", "keep": 7, "max_size": "100M"}


class TestLogrotate(unittest.TestCase):
    def render(self, files):
        env = jinja2.Environment(undefined=jinja2.StrictUndefined)  # noqa: S701 - renders a logrotate drop-in, never HTML
        return env.from_string(read_text(str(TEMPLATE))).render(
            WAZUH_AGENT_LOG_ROTATE_FILES=files, WAZUH_AGENT_LOG_ROTATE=SETTINGS
        )

    def test_every_file_shares_one_bounded_copytruncate_block(self):
        rendered = self.render(["/d/volumes/a/_data/access.log", "/d/volumes/b/_data/access.log"])
        head, body = rendered.split("{", 1)
        self.assertEqual(
            head.split(), ["/d/volumes/a/_data/access.log", "/d/volumes/b/_data/access.log"]
        )
        for line in ("daily", "rotate 7", "maxsize 100M", "copytruncate", "missingok"):
            self.assertIn(line, [row.strip() for row in body.splitlines()])


if __name__ == "__main__":
    unittest.main()
