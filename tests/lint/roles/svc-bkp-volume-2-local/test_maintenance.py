import importlib
import os
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, iter_project_files
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

_unit = importlib.import_module(
    "tests.unit.python.roles.svc-bkp-volume-2-local.test_maintenance"
)
SIGNAL_OWNERS = _unit.SIGNAL_OWNERS
signal_references = _unit.signal_references


def role_files():
    """Returns:
    Every file of the project's roles tree.
    """
    roles = f"{PROJECT_ROOT / 'roles'}{os.sep}"
    return [Path(path) for path in iter_project_files() if path.startswith(roles)]


def maintenance_consumers(roles_dir):
    """
    Args:
        roles_dir: the roles tree to read.

    Returns:
        The roles whose meta/services.yml sets ``maintenance.enabled``, the
        readers the backup role mounts the signal into.
    """
    consumers = set()
    for services_file in sorted(roles_dir.glob(f"*/{ROLE_FILE_META_SERVICES}")):
        services = load_yaml_any(str(services_file)) or {}
        entry = services.get("maintenance") if isinstance(services, dict) else None
        if isinstance(entry, dict) and entry.get("enabled") is not None:
            consumers.add(services_file.parent.parent.name)
    return consumers


class TestConsumers(unittest.TestCase):
    def test_no_vhost_serves_the_signal(self):
        roles = PROJECT_ROOT / "roles"
        readers = SIGNAL_OWNERS | maintenance_consumers(roles)
        self.assertEqual(signal_references(roles, readers, role_files()), [])


if __name__ == "__main__":
    unittest.main()
