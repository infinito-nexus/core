# covers: utils/cache/users/lazy.py utils/cache/users/__init__.py plugins/lookup/users.py plugins/lookup/config.py
from __future__ import annotations

import pickle
import re
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path
from typing import Any

from plugins.lookup.users import LookupModule
from utils.cache.base import _RENDER_GUARD
from utils.cache.users import get_lazy_users, get_merged_users, lazy
from utils.cache.yaml import dump_yaml_str
from utils.manager.value_generator import ValueGenerator
from utils.roles.mapping import ROLE_FILE_META_USERS
from utils.tests.caches import reset_caches

SCOPE = {"DOMAIN_PRIMARY": "example.org"}
USERS = {
    "alice": {"username": "alice", "description": "{{ TITLE }} alice"},
    "bob": {"username": "bob", "description": "{{ alice.description }} and bob"},
}
ALICE = "one alice"
BOB = "one alice and bob"


class CrossUserTemplar:
    """
    Args:
        roles_dir: the roles tree a reference reads.
        available_variables: the templar's own variables.
    """

    def __init__(self, roles_dir: Path, available_variables: dict[str, Any]) -> None:
        self.available_variables = dict(available_variables)
        self._roles_dir = roles_dir

    def _value(self, match: re.Match[str]) -> str:
        user, _, field = match.group(1).rpartition(".")
        if not user:
            return str(self.available_variables[field])
        users = get_lazy_users(
            variables=self.available_variables, roles_dir=self._roles_dir, templar=self
        )
        return users[user][field]

    def template(self, value: Any, **_options: Any) -> Any:
        if not isinstance(value, str):
            return value
        return re.sub(r"\{\{ ([\w.]+) \}\}", self._value, value)


class TestLazyUsers(unittest.TestCase):
    def setUp(self) -> None:
        reset_caches(files_changed=True)
        self.addCleanup(reset_caches, files_changed=True)
        self.roles = Path(self.enterContext(tempfile.TemporaryDirectory())) / "roles"
        path = self.roles / "web-app-foo" / ROLE_FILE_META_USERS
        path.parent.mkdir(parents=True)
        path.write_text(dump_yaml_str(USERS), encoding="utf-8")
        self.templar = CrossUserTemplar(self.roles, {"TITLE": "one"})

    def users(self, read, **scope: Any):
        return read(
            variables={**SCOPE, **scope}, roles_dir=self.roles, templar=self.templar
        )

    def spy(self):
        return mock.patch.object(
            lazy, "_render_with_templar", wraps=lazy._render_with_templar
        )

    def test_reading_one_user_renders_only_that_user(self) -> None:
        users = self.users(get_lazy_users)
        with self.spy() as spy:
            self.assertEqual(ALICE, users["alice"]["description"])
            self.assertEqual(ALICE, users["alice"]["description"])
        self.assertEqual([{"alice"}], [set(c.args[0]) for c in spy.call_args_list])

    @mock.patch.object(ValueGenerator, "generate_user_password", lambda *_: "drawn")
    def test_reading_one_at_a_time_equals_the_full_render(self) -> None:
        full = self.users(get_merged_users)
        self.assertIs(dict, type(full))
        self.assertEqual(ALICE, full["alice"]["description"])
        self.assertEqual(BOB, full["bob"]["description"])
        reset_caches(files_changed=False)
        users = self.users(get_lazy_users)
        self.assertIsInstance(users, lazy.LazyUsers)
        self.assertEqual(list(full), list(users))
        self.assertEqual(len(full), len(users))
        self.assertEqual(full, {key: users[key] for key in reversed(list(users))})

    def test_the_full_render_serves_the_users_already_read(self) -> None:
        users = self.users(get_lazy_users)
        bob = users["bob"]
        full = self.users(get_merged_users)
        self.assertIs(bob, full["bob"])
        self.assertIs(full, self.users(get_merged_users))

    def test_an_unknown_user_is_not_rendered(self) -> None:
        users = self.users(get_lazy_users)
        with self.spy() as spy:
            self.assertNotIn("carol", users)
            self.assertIsNone(users.get("carol"))
            self.assertEqual("none", users.get("carol", "none"))
            with self.assertRaises(KeyError):
                users["carol"]
        spy.assert_not_called()

    def test_get_does_not_hide_a_key_error_of_the_render(self) -> None:
        users = self.users(get_lazy_users)
        with (
            mock.patch.object(lazy, "_render_with_templar", side_effect=KeyError("x")),
            self.assertRaises(KeyError),
        ):
            users.get("alice", {})

    def test_a_failed_render_leaves_the_next_read_a_render(self) -> None:
        users = self.users(get_lazy_users)
        with (
            mock.patch.object(lazy, "_render_with_templar", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            users["bob"]
        self.assertFalse(getattr(_RENDER_GUARD, "users", False))
        self.assertFalse(users.rendering)
        self.assertEqual(BOB, users["bob"]["description"])

    def test_a_later_read_renders_with_the_scope_of_the_creating_call(self) -> None:
        users = self.users(get_lazy_users)
        self.templar.available_variables = {"TITLE": "two"}
        self.assertEqual(ALICE, users["alice"]["description"])
        self.assertEqual({"TITLE": "two"}, self.templar.available_variables)

    def test_a_secondary_address_in_the_mailbox_domain_is_dropped(self) -> None:
        policy = {"services": {"keycloak": {"email": {"policy": "mailbox"}}}}
        users = self.users(
            get_lazy_users,
            applications={"web-app-keycloak": policy},
            users={
                "alice": {"email": "{{ TITLE }}@example.org"},
                "bob": {"email": "{{ TITLE }}@example.net"},
            },
        )
        self.assertEqual("", users["alice"]["secondary_email"])
        self.assertEqual("one@example.net", users["bob"]["secondary_email"])

    def test_a_copy_and_a_pickle_hold_the_rendered_users(self) -> None:
        users = self.users(get_lazy_users)
        copied = pickle.loads(pickle.dumps(users))  # noqa: S301 - made in this line
        self.assertIs(dict, type(copied))
        self.assertEqual(BOB, copied["bob"]["description"])

    def test_the_lookup_of_one_user_does_not_see_the_error_of_another(self) -> None:
        render = lazy._render_with_templar

        def refuse_bob(value, **options):
            if "bob" in value:
                raise LookupError("no credential for bob")
            return render(value, **options)

        lookup = LookupModule()
        lookup._templar = self.templar
        with mock.patch.object(lazy, "_render_with_templar", side_effect=refuse_bob):
            alice = lookup.run(["alice"], variables=SCOPE, roles_dir=self.roles)[0]
            self.assertEqual(ALICE, alice["description"])
            for terms in (["bob"], []):
                with self.subTest(terms=terms), self.assertRaises(LookupError):
                    lookup.run(terms, variables=SCOPE, roles_dir=self.roles)


if __name__ == "__main__":
    unittest.main()
