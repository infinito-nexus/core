from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

TASKS = PROJECT_ROOT / "roles/web-app-zammad" / "tasks/01_manager_ops/oidc.yml"
OIDC_TASK = "📌 apply OIDC settings in Zammad (post-bootstrap; idempotent)"
SECRET_READS = re.compile(r"OIDC_CLIENT_SECRET|OIDC\.CLIENT\.SECRET")


def oidc_task() -> dict:
    return next(
        task
        for task in load_yaml_str(read_text(str(TASKS)))
        if task["name"] == OIDC_TASK
    )


class TestZammadCredentialSetting(unittest.TestCase):
    def test_the_settings_task_hands_zammad_no_client_secret(self) -> None:
        shell = oidc_task()["ansible.builtin.shell"]
        self.assertEqual(SECRET_READS.findall(shell["cmd"] + shell["stdin"]), [])


if __name__ == "__main__":
    unittest.main()
