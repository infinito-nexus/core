# covers: roles/web-app-weblate/** roles/web-app-weblate/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import unittest

import jinja2

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.users import get_user_defaults
from utils.cache.users.scope import is_container_scoped
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_USERS, ROLE_FILE_META_VOLUMES

ROLES = PROJECT_ROOT / "roles"
ROLE = ROLES / "web-app-weblate"


class TestCacheVolumeNfsOwner(unittest.TestCase):
    def test_cache_volume_root_belongs_to_the_weblate_user(self) -> None:
        role_users = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_USERS)))
        container_users = [
            key for key, user in role_users.items() if is_container_scoped(user)
        ]
        self.assertEqual(len(container_users), 1, container_users)
        users = get_user_defaults(roles_dir=ROLES)
        nfs = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_VOLUMES)))["cache"][
            "nfs"
        ]
        rendered = {
            field: jinja2.Environment(autoescape=True)
            .from_string(str(value))
            .render(lookup=lambda kind, key: {"users": users}[kind][key])
            for field, value in nfs.items()
        }
        self.assertEqual(
            rendered,
            {"uid": str(users[container_users[0]]["uid"]), "gid": "0", "mode": "0770"},
            "the swarm NFS prep pre-creates the static tmpfs mountpoint inside "
            "weblate_cache, so docker no longer copies the image's /app/cache "
            "(owned by the weblate user, group root, 0770) onto the volume; the "
            "NFS prep has to set that owner and mode itself, or the weblate user "
            "cannot create /app/cache/avatar, ssh and matplotlib",
        )


if __name__ == "__main__":
    unittest.main()
