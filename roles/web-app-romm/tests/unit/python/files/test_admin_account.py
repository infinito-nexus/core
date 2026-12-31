import asyncio
import types
import unittest

from . import load_script

NAME = "romm-breakglass"
EMAIL = "breakglass@example.org"
SECRET = "example"


def account(**fields):
    values = {
        "id": 1,
        "username": NAME,
        "email": EMAIL,
        "role": "admin",
        "enabled": True,
        "oidc_issuer": None,
        "oidc_sub": None,
        "hashed_password": f"hash:{SECRET}",
        **fields,
    }
    return types.SimpleNamespace(**values)


class FakeRomm:
    def __init__(self, *stored, tokens=()):
        self.stored = stored
        self.client_tokens = list(tokens)
        self.created = []
        self.updates = []
        self.app = types.SimpleNamespace(
            auth=self,
            users=self,
            tokens=self,
            user_model=lambda **fields: fields,
            roles=types.SimpleNamespace(ADMIN="admin"),
        )

    def get_user_by_username(self, username):
        return next((user for user in self.stored if user.username == username), None)

    def get_user_by_email(self, email):
        return next((user for user in self.stored if user.email == email), None)

    def add_user(self, fields):
        self.created.append(fields)

    def get_password_hash(self, password):
        return f"hash:{password}"

    def verify_password(self, password, hashed):
        return hashed == f"hash:{password}"

    async def apply_user_update(self, user_id, data, revoke_sessions_for):
        self.updates.append((user_id, data, revoke_sessions_for))

    def get_token_ids_by_users(self, user_ids):
        return list(self.client_tokens)

    def delete_token(self, token_id):
        self.client_tokens.remove(token_id)


class RommAdminAccountTests(unittest.TestCase):
    def converge(self, romm, keep_tokens):
        return asyncio.run(
            load_script("admin_account").converge(
                romm.app, NAME, EMAIL, SECRET, keep_tokens
            )
        )

    def test_the_first_start_creates_the_administrator(self):
        romm = FakeRomm()

        self.assertTrue(self.converge(romm, keep_tokens=True))
        self.assertEqual(
            romm.created,
            [
                {
                    "username": NAME,
                    "hashed_password": f"hash:{SECRET}",
                    "email": EMAIL,
                    "role": "admin",
                    "enabled": True,
                }
            ],
        )

    def test_a_converged_administrator_is_unchanged_and_keeps_its_tokens(self):
        romm = FakeRomm(account(), tokens=[11])

        self.assertFalse(self.converge(romm, keep_tokens=True))
        self.assertEqual((romm.created, romm.updates), ([], []))
        self.assertEqual(romm.client_tokens, [11])

    def test_the_break_glass_account_keeps_no_token(self):
        romm = FakeRomm(account(), tokens=[11])

        self.assertTrue(self.converge(romm, keep_tokens=False))
        self.assertEqual((romm.updates, romm.client_tokens), ([], []))
        self.assertFalse(self.converge(romm, keep_tokens=False))

    def test_a_drifted_account_is_repaired_and_loses_its_sessions_and_tokens(self):
        romm = FakeRomm(
            account(role="user", enabled=False, oidc_sub="x", hashed_password="old"),
            tokens=[11, 12],
        )

        self.assertTrue(self.converge(romm, keep_tokens=True))
        self.assertEqual(
            romm.updates,
            [
                (
                    1,
                    {
                        "role": "admin",
                        "enabled": True,
                        "oidc_sub": None,
                        "hashed_password": f"hash:{SECRET}",
                    },
                    NAME,
                )
            ],
        )
        self.assertEqual(romm.client_tokens, [])

    def test_a_renamed_administrator_gets_its_name_back(self):
        romm = FakeRomm(account(username="somebody"))

        self.assertTrue(self.converge(romm, keep_tokens=True))
        self.assertEqual(romm.created, [])
        self.assertEqual(romm.updates, [(1, {"username": NAME}, "somebody")])

    def test_another_account_never_keeps_the_address_of_the_administrator(self):
        romm = FakeRomm(
            account(email="other@example.org"), account(id=2, username="somebody")
        )

        self.assertTrue(self.converge(romm, keep_tokens=True))
        self.assertEqual(
            romm.updates,
            [(2, {"email": None}, "somebody"), (1, {"email": EMAIL}, NAME)],
        )


if __name__ == "__main__":
    unittest.main()
