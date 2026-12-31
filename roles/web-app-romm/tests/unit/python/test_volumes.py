import posixpath
import unittest

from jinja2.nativetypes import NativeEnvironment

from plugins.lookup.container_volumes import container_volumes
from utils.cache.yaml import load_yaml_str

ROLE = "web-app-romm"
CONFIG_DIR = "/opt/compose/romm/config"
TARGET = "/romm/library/roms"


def _library_mounts(root, uploads):
    """Return the mounts of the game library as the compose file names them.

    Args:
        root: value of services.romm.library.root.
        uploads: value of services.romm.library.uploads.
    """
    answers = {
        ("config", "services.romm.library.root"): root,
        ("config", "services.romm.library.uploads"): uploads,
        ("container", "directories.config"): CONFIG_DIR,
    }
    env = NativeEnvironment()
    env.filters["bool"] = bool
    env.filters["path_join"] = lambda parts: posixpath.join(*parts)
    env.globals["lookup"] = lambda plugin, _role, key: answers[plugin, key]
    block = load_yaml_str(
        container_volumes(
            {},
            ROLE,
            "romm",
            render_jinja=lambda text: env.from_string(text).render(),
        )
    )
    return [
        mount
        for mount in block["volumes"]
        if isinstance(mount, str) and TARGET in mount.split(":")
    ]


class TestRommLibraryMount(unittest.TestCase):
    def test_a_named_folder_is_read_only_without_uploads(self):
        self.assertEqual(
            _library_mounts("/srv/games", False), [f"/srv/games/roms:{TARGET}:ro"]
        )

    def test_a_named_folder_is_writable_with_uploads(self):
        self.assertEqual(
            _library_mounts("/srv/games", True), [f"/srv/games/roms:{TARGET}"]
        )

    def test_the_volume_is_read_only_without_uploads(self):
        self.assertEqual(_library_mounts("", False), [f"library:{TARGET}:ro"])

    def test_the_volume_is_writable_with_uploads(self):
        self.assertEqual(_library_mounts("", True), [f"library:{TARGET}"])


if __name__ == "__main__":
    unittest.main()
