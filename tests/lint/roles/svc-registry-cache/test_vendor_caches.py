from __future__ import annotations

import json
import unittest

from plugins.lookup.registry_vendors import registry_of
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.docker.image.ref import DOCKER_HUB_REGISTRIES
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles" / "svc-registry-cache"
CORE_TASKS = ROLE / "tasks" / "00_core.yml"
VENDOR_ENV_TASKS = ROLE / "tasks" / "utils" / "vendor_env.yml"
CONSTRUCTOR = PROJECT_ROOT / "tasks" / "stages" / "01_constructor.yml"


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


class TestBootstrapOrder(unittest.TestCase):
    def test_every_role_bootstrapped_up_to_the_cache_pulls_docker_hub_only(self):
        loop = next(
            task["loop"]
            for task in load_yaml_any(str(CONSTRUCTOR))
            if isinstance(task, dict)
            and isinstance(task.get("loop"), list)
            and "svc-registry" in task["loop"]
        )
        groups = loop[: loop.index("svc-registry") + 1]
        offenders = []
        for services_file in sorted(
            PROJECT_ROOT.glob(f"roles/*/{ROLE_FILE_META_SERVICES}")
        ):
            role = services_file.parent.parent.name
            if not any(role.startswith(f"{group}-") for group in groups):
                continue
            for key, entry in (load_yaml(str(services_file)) or {}).items():
                image = entry.get("image") if isinstance(entry, dict) else None
                registry = registry_of(str(image)) if image else None
                if registry and registry not in DOCKER_HUB_REGISTRIES:
                    offenders.append(f"{role}.{key}: {image}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
