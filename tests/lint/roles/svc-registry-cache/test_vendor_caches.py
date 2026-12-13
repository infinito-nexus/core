from __future__ import annotations

import json
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles" / "svc-registry-cache"
CORE_TASKS = ROLE / "tasks" / "00_core.yml"
VENDOR_ENV_TASKS = ROLE / "tasks" / "utils" / "vendor_env.yml"


def _tasks():
    return load_yaml_any(str(CORE_TASKS))


def _vendor_block():
    return next(task for task in _tasks() if "block" in task)


class TestWithoutVendors(unittest.TestCase):
    def test_every_vendor_task_waits_for_a_vendor(self):
        block = _vendor_block()
        outside = [task for task in _tasks() if task is not block]
        self.assertFalse(
            any("openssl" in json.dumps(task) for task in outside),
            "a certificate task runs without a vendor",
        )


class TestVendorCaches(unittest.TestCase):
    def test_a_loop_task_renders_one_env_file_per_vendor_before_compose(self):
        self.assertIn(
            "utils/vendor_env.yml",
            [
                task.get("ansible.builtin.include_tasks")
                for task in _vendor_block()["block"]
            ],
        )
        tasks = load_yaml_any(str(VENDOR_ENV_TASKS))
        render = next(task for task in tasks if "stack_host_template" in task)
        self.assertEqual(render["stack_host_template"]["src"], "vendor.env.j2")
        self.assertEqual(
            render["stack_host_template"]["dest"],
            "{{ REGISTRY_CACHE_VENDOR_ENV_FILES[registry_cache_vendor_service.value] }}",
        )
        self.assertEqual(
            render["loop"], "{{ REGISTRY_CACHE_VENDOR_SERVICES | dict2items }}"
        )
        self.assertEqual(
            render["vars"]["registry_cache_vendor"],
            "{{ registry_cache_vendor_service.key }}",
        )
        self.assertEqual(render["notify"], "compose-up")
        directory = next(task for task in tasks if "ansible.builtin.file" in task)
        self.assertLess(tasks.index(directory), tasks.index(render))
        self.assertEqual(
            directory["ansible.builtin.file"]["path"], "{{ REGISTRY_CACHE_ENV_DIR }}"
        )
        compose = next(i for i, task in enumerate(_tasks()) if "include_role" in task)
        self.assertLess(_tasks().index(_vendor_block()), compose)


if __name__ == "__main__":
    unittest.main()
