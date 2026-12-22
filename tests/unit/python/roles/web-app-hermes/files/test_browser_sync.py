from __future__ import annotations

import unittest

from ._vault_mirror_fakes import SEED, URL, USER, FakeStore, FakeVault, entry, load

SYNC = load("vault_mirror_sync_under_test", "browser_sync.py")


class TestMirror(unittest.TestCase):
    def test_sync_adds_the_login_with_its_exact_origin_and_otp(self) -> None:
        vault = FakeVault({"Accounts/microblog": entry(SEED, USER, URL)})
        store = FakeStore()
        out = SYNC.mirror(vault, "Accounts/microblog", lambda: store)
        self.assertEqual("added", out["result"])
        stored = store.items[out["handle"]]
        self.assertEqual(URL, stored["origin"])
        self.assertEqual("email", stored["secret"]["identifier_type"])
        self.assertEqual(SEED, stored["secret"]["otp_secret"])
        self.assertTrue(out["has_otp"])

    def test_a_second_sync_updates_the_one_item(self) -> None:
        vault = FakeVault({"A/x": entry(None, USER, URL)})
        store = FakeStore()
        first = SYNC.mirror(vault, "A/x", lambda: store)
        second = SYNC.mirror(vault, "A/x", lambda: store)
        self.assertEqual(("added", "updated"), (first["result"], second["result"]))
        self.assertEqual(1, len(store.items))

    def test_a_name_without_at_is_a_username(self) -> None:
        vault = FakeVault({"A/x": entry(None, "agent", URL)})
        store = FakeStore()
        out = SYNC.mirror(vault, "A/x", lambda: store)
        self.assertEqual(
            "username", store.items[out["handle"]]["secret"]["identifier_type"]
        )

    def test_an_entry_without_url_is_refused(self) -> None:
        vault = FakeVault({"A/x": entry(None, USER, "")})
        with self.assertRaises(ValueError):
            SYNC.mirror(vault, "A/x", FakeStore)

    def test_register_generates_stores_and_mirrors(self) -> None:
        vault = FakeVault()
        store = FakeStore()
        account = SYNC.Account(USER, "https://pictures.example.org", 40)
        out = SYNC.register(vault, "Accounts/pictures", account, lambda: store)
        self.assertEqual([("Accounts/pictures", 40)], vault.added)
        self.assertEqual("https://pictures.example.org", out["origin"])

    def test_a_hermes_without_browser_vault_gets_a_clear_error(self) -> None:
        def missing() -> object:
            raise ImportError("agent.vault_store")

        with self.assertRaises(ValueError) as caught:
            SYNC.mirror(FakeVault({"A/x": entry(None, USER, URL)}), "A/x", missing)
        self.assertIn("1.0", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
