from __future__ import annotations

import unittest
from typing import Any

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles" / "web-app-erpnext" / "tasks"
INSTALL = "🛂 Install the sign-in role mapping app and its settings"
RESTART = "🔄 Restart Frappe so all workers load the sign-in app first"


def _load(name: str) -> list[dict[str, Any]]:
    return DataLoader().load_from_file(str(TASKS / name), trusted_as_template=True)


class TestSignInAppRestart(unittest.TestCase):
    def test_the_restart_runs_before_any_sign_in_setting_changes(self) -> None:
        tasks = _load("01_manager_ops.yml")
        names = [str(task.get("name")) for task in tasks]
        includes = [str(task.get("include_tasks")) for task in tasks]

        self.assertLess(names.index(INSTALL), names.index(RESTART))
        self.assertLess(
            names.index(RESTART), includes.index("addons/social_login_key.yml")
        )
        self.assertLess(names.index(RESTART), includes.index("03_ldap.yml"))


if __name__ == "__main__":
    unittest.main()
