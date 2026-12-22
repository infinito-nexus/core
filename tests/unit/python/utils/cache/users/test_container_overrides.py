# covers: ansible.cfg default.env meta/distros.yml roles/**
from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from utils.cache import users as cache_users
from utils.cache.reset import _reset_cache_for_tests
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_USERS


def _roles_with_container_user(tmp: str) -> Path:
    roles = Path(tmp) / "roles"
    app = roles / "web-app-foo"
    (app / ROLE_FILE_META_SERVICES).parent.mkdir(parents=True)
    (app / ROLE_FILE_META_SERVICES).write_text("{}\n", encoding="utf-8")
    (app / ROLE_FILE_META_USERS).write_text(
        'foo:\n  description: "test-only user"\n', encoding="utf-8"
    )
    store = roles / "web-svc-seaweedfs" / ROLE_FILE_META_USERS
    store.parent.mkdir(parents=True)
    store.write_text(
        "seaweed: {uid: 1000, scope: container, accounts: []}\n", encoding="utf-8"
    )
    return roles


def _merge(roles: Path, seaweed: dict) -> dict:
    return cache_users.get_merged_users(
        variables={"users": {"seaweed": seaweed}}, roles_dir=roles, templar=None
    )


class TestContainerOverrides(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()

    def test_an_inventory_user_on_a_container_key_without_accounts_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _roles_with_container_user(tmp)
            with self.assertRaisesRegex(
                ValueError, "'seaweed' overrides the container user 'seaweed'"
            ):
                _merge(roles, {"firstname": "Sea"})

    def test_an_inventory_user_on_a_container_key_stating_accounts_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            merged = _merge(_roles_with_container_user(tmp), {"accounts": ["identity"]})
        self.assertEqual(merged["seaweed"]["accounts"], ["identity"])

    def test_negative_control_without_the_guard_the_inventory_user_loses_its_accounts(
        self,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _roles_with_container_user(tmp)
            with mock.patch.object(
                cache_users, "_validate_container_overrides", lambda *args: None
            ):
                merged = _merge(roles, {"firstname": "Sea"})
        self.assertEqual(merged["seaweed"]["accounts"], [])


if __name__ == "__main__":
    unittest.main()
