from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

VHOST_TASKS = PROJECT_ROOT / "roles/svc-stack/tasks/proxy/vhost.yml"
SHARED = {
    "application_id": "{{ front_proxy_application_id }}",
    "domain": "{{ front_proxy_domain }}",
    "http_port": "{{ front_proxy_http_port }}",
    "proxy_service_key": "{{ front_proxy_service_key }}",
    "proxy_internal_port": "{{ front_proxy_internal_port }}",
}
INCLUDE_ROLE_KEYS = ("include_role", "ansible.builtin.include_role")


class TestVhostScope(unittest.TestCase):
    def test_no_plain_vhost_task_binds_a_shared_name_as_a_task_var(self) -> None:
        for task in load_yaml_any(VHOST_TASKS):
            if any(key in task for key in INCLUDE_ROLE_KEYS):
                continue
            with self.subTest(task=task.get("name")):
                self.assertEqual(sorted(set(task.get("vars") or {}) & set(SHARED)), [])


if __name__ == "__main__":
    unittest.main()
