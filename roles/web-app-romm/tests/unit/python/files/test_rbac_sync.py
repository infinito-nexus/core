import asyncio
import types
import unittest

from . import load_script

EDITOR_GROUP = 7
BREAKGLASS = "romm-breakglass"
PLACEHOLDER = "placeholder"


def person(username, email=None):
    return {
        "username": username,
        "email": f"{username}@example.org" if email is None else email,
        "name": username,
    }


def account(user_id, username, **fields):
    values = {
        "id": user_id,
        "username": username,
        "email": f"{username}@example.org",
        "role": "user",
        "enabled": True,
        "permission_group_id": None,
        "oidc_issuer": "issuer",
        "oidc_sub": f"sub-{user_id}",
        "has_password": False,
        **fields,
    }
    return types.SimpleNamespace(**values)


class FakeRomm:
    def __init__(self, stored, tokens=None, late_tokens=()):
        self.stored = stored
        self.late_tokens = list(late_tokens)
        self.client_tokens = {user.id: [] for user in stored} | (tokens or {})
        self.overrides_cleared = []
        self.updates = {}
        self.revoked = []
        self.created = []
        self.app = types.SimpleNamespace(
            auth=self,
            users=self,
            tokens=self,
            permissions=self,
            user_model=lambda **fields: fields,
            roles=types.SimpleNamespace(ADMIN="admin", USER="user"),
            editor_group=EDITOR_GROUP,
            sanitize=lambda name, fallback: name.replace(".", "-") or fallback,
            placeholder=lambda: PLACEHOLDER,
        )

    def get_users(self):
        return self.stored

    def add_user(self, fields):
        self.created.append(fields)

    async def apply_user_update(self, user_id, data, revoke_sessions_for):
        self.client_tokens[user_id] += self.late_tokens
        self.updates[user_id] = data
        self.revoked.append(revoke_sessions_for)

    def get_token_ids_by_users(self, user_ids):
        return [token for user_id in user_ids for token in self.client_tokens[user_id]]

    def delete_token(self, token_id):
        for tokens in self.client_tokens.values():
            if token_id in tokens:
                tokens.remove(token_id)

    def replace_user_overrides(self, user_id, overrides):
        self.overrides_cleared.append((user_id, overrides))


class RommRbacSyncTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_script("rbac_sync")

    def sync(self, romm, **members):
        accounts, refused = self.mod.plan(members)
        lines = asyncio.run(self.mod.converge(romm.app, accounts, [BREAKGLASS]))
        return lines, refused

    def test_a_member_without_an_account_gets_one_with_the_rights_of_the_role(self):
        romm = FakeRomm([])
        lines, _ = self.sync(
            romm,
            administrator=[person("ada")],
            editor=[person("eve")],
            player=[person("pia")],
        )

        self.assertEqual(
            {
                user["username"]: (user["role"], user["permission_group_id"])
                for user in romm.created
            },
            {
                "ada": ("admin", None),
                "eve": ("user", EDITOR_GROUP),
                "pia": ("user", None),
            },
        )
        self.assertEqual(
            {user["hashed_password"] for user in romm.created}, {PLACEHOLDER}
        )
        self.assertEqual(lines[0], "CHANGED ada created")

    def test_an_account_without_a_role_group_is_disabled_and_loses_its_rights(self):
        romm = FakeRomm(
            [account(1, "mallory", role="admin", has_password=True)],
            tokens={1: [11]},
            late_tokens=[12],
        )
        self.sync(romm)

        self.assertEqual(
            romm.updates,
            {1: {"enabled": False, "role": "user", "hashed_password": PLACEHOLDER}},
        )
        self.assertEqual(romm.revoked, ["mallory"])
        self.assertEqual(romm.client_tokens, {1: []})
        self.assertEqual(romm.overrides_cleared, [(1, [])])

    def test_a_password_set_in_romm_goes_together_with_the_tokens_made_with_it(self):
        romm = FakeRomm([account(1, "pia", has_password=True)], tokens={1: [11]})
        self.sync(romm, player=[person("pia")])

        self.assertEqual(romm.updates, {1: {"hashed_password": PLACEHOLDER}})
        self.assertEqual(romm.client_tokens, {1: []})
        self.assertEqual(romm.overrides_cleared, [])

    def test_the_local_administrator_is_untouched_and_its_name_is_never_given_away(
        self,
    ):
        romm = FakeRomm([account(1, BREAKGLASS, role="admin", has_password=True)])
        self.sync(romm, player=[person(BREAKGLASS, "other@example.org")])

        self.assertEqual(romm.updates, {})
        self.assertEqual(romm.created[0]["username"], f"{BREAKGLASS}-2")

    def test_a_taken_username_never_hands_over_the_rights_of_its_real_owner(self):
        romm = FakeRomm([account(1, "carol", email="bob@example.org")])
        self.sync(romm, player=[person("bob")], administrator=[person("carol")])

        self.assertEqual(romm.updates, {})
        self.assertEqual(
            [(user["username"], user["email"], user["role"]) for user in romm.created],
            [("carol-2", "carol@example.org", "admin")],
        )

    def test_a_new_address_keeps_the_account_but_cuts_every_older_way_into_it(self):
        romm = FakeRomm(
            [account(1, "pia", email="old@example.org")], tokens={1: [11, 12]}
        )
        self.sync(romm, player=[person("pia")])

        self.assertEqual(
            romm.updates,
            {1: {"email": "pia@example.org", "oidc_issuer": None, "oidc_sub": None}},
        )
        self.assertEqual(romm.client_tokens, {1: []})
        self.assertEqual(romm.revoked, ["pia"])
        self.assertEqual(romm.created, [])

    def test_the_editor_group_follows_the_role_and_other_groups_stay(self):
        romm = FakeRomm(
            [
                account(1, "eve"),
                account(2, "pia", permission_group_id=EDITOR_GROUP),
                account(3, "kid", permission_group_id=3),
            ]
        )
        self.sync(romm, editor=[person("eve")], player=[person("pia"), person("kid")])

        self.assertEqual(
            romm.updates,
            {
                1: {"permission_group_id": EDITOR_GROUP},
                2: {"permission_group_id": None},
            },
        )
        self.assertEqual(romm.overrides_cleared, [(1, []), (2, [])])

    def test_a_converged_member_with_an_address_in_other_case_is_unchanged(self):
        romm = FakeRomm([account(1, "pia", email="Pia@Example.org")], tokens={1: [11]})

        self.assertEqual(self.sync(romm, player=[person("pia")]), ([], []))
        self.assertEqual(romm.updates, {})
        self.assertEqual(romm.client_tokens, {1: [11]})

    def test_members_without_a_distinct_address_get_no_account(self):
        romm = FakeRomm([account(1, "pia", email="family@example.org")])
        _, refused = self.sync(
            romm,
            administrator=[person("ada", "family@example.org")],
            player=[person("pia", "Family@example.org"), person("kid", "")],
        )

        self.assertEqual(len(refused), 3)
        self.assertEqual(romm.created, [])
        self.assertEqual(romm.updates, {1: {"enabled": False}})


if __name__ == "__main__":
    unittest.main()
