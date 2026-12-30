import re
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles" / "sys-svc-container"
FIRST_STABLE_READDIR = (1, 16)


def pin():
    """
    Returns:
        The ``fuse_overlayfs`` entry of the role's ``meta/services.yml``.
    """
    return load_yaml_any(ROLE / ROLE_FILE_META_SERVICES)["fuse_overlayfs"]


class TestFuseOverlayfsRelease(unittest.TestCase):
    def test_pinned_release_lists_large_directories_once(self):
        match = re.fullmatch(r"(\d+)\.(\d+)(?:\.\d+)?", pin()["version"])
        self.assertIsNotNone(match, pin()["version"])
        self.assertGreaterEqual(
            tuple(int(part) for part in match.groups()), FIRST_STABLE_READDIR
        )

    def test_updater_moves_every_digest_with_the_version(self):
        entry = pin()
        moved = {item["checksum_key"] for item in entry["update"]}
        pinned = {key for key in entry if key.startswith("sha256_")}
        self.assertEqual(moved, pinned)
        for item in entry["update"]:
            architecture = item["checksum_key"].removeprefix("sha256_")
            self.assertEqual(item["checksum_url"], entry[f"url_{architecture}"])


if __name__ == "__main__":
    unittest.main()
