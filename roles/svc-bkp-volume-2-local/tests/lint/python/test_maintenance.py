import importlib
import os
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, iter_project_files
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

_unit = importlib.import_module(
    "roles.svc-bkp-volume-2-local.tests.unit.python.test_maintenance"
)
SIGNAL_OWNERS = _unit.SIGNAL_OWNERS
signal_references = _unit.signal_references


def role_files():
    """Returns:
    Every file of the project's roles tree.
    """
    roles = f"{PROJECT_ROOT / 'roles'}{os.sep}"
    return [Path(path) for path in iter_project_files() if path.startswith(roles)]


class TestConsumers(unittest.TestCase):
    def test_no_core_role_mounts_the_signal_today(self):
        consumers = []
        roles = PROJECT_ROOT / "roles"
        for services_file in sorted(roles.glob(f"*/{ROLE_FILE_META_SERVICES}")):
            services = load_yaml_any(str(services_file)) or {}
            if isinstance(services, dict) and "maintenance" in services:
                consumers.append(services_file.parent.parent.name)
        self.assertEqual(consumers, [])

    def test_no_vhost_serves_the_signal(self):
        self.assertEqual(
            signal_references(PROJECT_ROOT / "roles", SIGNAL_OWNERS, role_files()), []
        )


if __name__ == "__main__":
    unittest.main()
