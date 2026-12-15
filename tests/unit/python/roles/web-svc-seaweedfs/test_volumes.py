import unittest

from plugins.lookup.container_volumes import container_volumes
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

ROLE = "web-svc-seaweedfs"
ROLE_DIR = PROJECT_ROOT / "roles" / ROLE
CONFIG_DIR = "/opt/compositions/web-svc-seaweedfs/volumes/s3"
TARGET = "/etc/seaweedfs/s3"


def _render_source(expression):
    if "{{" not in expression:
        return expression
    if "'s3' ]" not in expression:
        raise AssertionError(f"unexpected bind source {expression!r}")
    return CONFIG_DIR


class TestSeaweedfsVolumes(unittest.TestCase):
    def setUp(self):
        self.entry = load_yaml_any(str(ROLE_DIR / ROLE_FILE_META_VOLUMES))["s3_config"]

    def test_the_s3_config_is_mounted_as_a_directory(self):
        self.assertEqual(self.entry["type"], "bind")
        self.assertTrue(self.entry["read_only"])
        self.assertEqual([mount["target"] for mount in self.entry["mounts"]], [TARGET])
        block = load_yaml_str(
            container_volumes({}, ROLE, "seaweedfs", render_jinja=_render_source)
        )
        self.assertIn(f"{CONFIG_DIR}:{TARGET}:ro", block["volumes"])
        self.assertNotIn("configs", block)


if __name__ == "__main__":
    unittest.main()
