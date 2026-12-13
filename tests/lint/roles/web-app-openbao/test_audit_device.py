from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"


class TestThePlaintextLeakCheck(unittest.TestCase):
    def test_both_log_checks_follow_the_probe_read(self) -> None:
        tasks = load_yaml_any(str(ROLE_DIR / "tasks/03_policies.yml"))
        order = [task.get("register") for task in tasks]
        probe = order.index("openbao_audit_probe")
        self.assertLess(probe, order.index("openbao_audit_entries"))
        self.assertLess(probe, order.index("openbao_audit_leak"))


if __name__ == "__main__":
    unittest.main()
