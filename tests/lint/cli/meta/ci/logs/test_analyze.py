import unittest

from cli.meta.ci.logs.analyze.__main__ import RESCUE_FAIL_TASK
from utils.cache.files import PROJECT_ROOT, read_text


class TestExtract(unittest.TestCase):
    def test_rescue_fail_task_matches_the_playbook(self):
        playbook = read_text(str(PROJECT_ROOT / "playbook.yml"))
        self.assertIn(f'name: "{RESCUE_FAIL_TASK}"', playbook)


if __name__ == "__main__":
    unittest.main()
