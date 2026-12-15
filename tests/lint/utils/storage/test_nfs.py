import importlib
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES
from utils.storage.nfs import nested_tmpfs_mountpoints

_unit = importlib.import_module("tests.unit.python.utils.storage.test_nfs")
_every_volume_on_nfs = _unit._every_volume_on_nfs


class TestNfsRoleVolumes(unittest.TestCase):
    def test_every_role_declares_a_mode_on_its_nested_tmpfs_mounts(self):
        for path in sorted(
            (PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_VOLUMES}")
        ):
            volumes = load_yaml_str(read_text(str(path)))
            if not isinstance(volumes, dict):
                continue
            with self.subTest(role=path.parent.parent.name):
                nested_tmpfs_mountpoints(volumes, _every_volume_on_nfs(volumes))


if __name__ == "__main__":
    unittest.main()
