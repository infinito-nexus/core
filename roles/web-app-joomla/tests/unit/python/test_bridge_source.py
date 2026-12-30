# covers: roles/web-app-joomla/meta/services.yml utils/update/**
from __future__ import annotations

import unittest
import unittest.mock as mock

from utils.cache.files import PROJECT_ROOT
from utils.update import source

RELEASED = ["5.4.9", "5.4.10", "5.4.12"]
TAGGED = [*RELEASED, "5.4.12-rc1", "5.4.100", "5.4.112", "6.2.2"]
IMAGES = [f"{version}{flavour}" for version in RELEASED for flavour in ("", "-apache")]


class TestBridgeSource(unittest.TestCase):
    def test_a_tag_without_a_release_is_no_upgrade(self) -> None:
        bridges = [
            entry
            for entry in source.service_entries(PROJECT_ROOT)
            if entry.role == "web-app-joomla" and entry.key.startswith("upgrade.")
        ]
        with (
            mock.patch.object(source, "git_ls_remote_tags", return_value=TAGGED),
            mock.patch.object(source, "registry_v2_tags", return_value=IMAGES),
        ):
            updates = source.outdated(bridges, PROJECT_ROOT)
        self.assertTrue(bridges)
        self.assertLessEqual({update.latest for update in updates}, set(RELEASED))


if __name__ == "__main__":
    unittest.main()
