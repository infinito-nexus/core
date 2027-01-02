from __future__ import annotations

import copy
import importlib
import unittest

from ansible.errors import AnsibleFilterError

invite_url = importlib.import_module("roles.web-app-keycloak.filter_plugins.invite_url")

SHOP = "https://shop.example.com"
CLIENTS = [
    {"clientId": "account", "redirectUris": ["/realms/x/account/*"]},
    {"clientId": "shop", "baseUrl": SHOP, "redirectUris": [f"{SHOP}/*"]},
    {"clientId": "other", "baseUrl": SHOP, "redirectUris": [f"{SHOP}/*"]},
]
MANAGED = ["shop", "other"]


def returned(url: str, **fields: object) -> list[dict]:
    """
    Args:
        url: the wanted address of the client ``shop``.
        fields: what that client holds instead.
    """
    clients = [c | fields if c["clientId"] == "shop" else c for c in CLIENTS]
    return invite_url.kc_invite_return(clients, "shop", url, MANAGED)


class TestInviteReturn(unittest.TestCase):
    def test_only_the_invite_client_gets_the_address(self) -> None:
        before = copy.deepcopy(CLIENTS)
        account, shop, other = returned(f"{SHOP}/welcome?from=invite")
        self.assertEqual(shop, CLIENTS[1] | {"baseUrl": f"{SHOP}/welcome?from=invite"})
        self.assertEqual([account, other], [CLIENTS[0], CLIENTS[2]])
        self.assertEqual(CLIENTS, before)

    def test_every_address_below_an_allowed_one_passes(self) -> None:
        for url in (SHOP, f"{SHOP}/", f"{SHOP}/a/b.html", f"{SHOP}/a?next=/b?c"):
            with self.subTest(url):
                self.assertEqual(returned(url)[1]["baseUrl"], url)

    def test_an_exact_entry_allows_that_address_alone(self) -> None:
        only = {"redirectUris": [f"{SHOP}/joined"]}
        self.assertEqual(
            returned(f"{SHOP}/joined", **only)[1]["baseUrl"], f"{SHOP}/joined"
        )
        for url in (f"{SHOP}/joined/x", f"{SHOP}/joined?x=1", f"{SHOP}/", SHOP):
            with self.subTest(url), self.assertRaises(AnsibleFilterError):
                returned(url, **only)

    def test_an_address_outside_the_allowed_ones_is_refused(self) -> None:
        for url in (
            "https://evil.example.com/",
            "http://shop.example.com/",
            "https://shop.example.com.evil.example/",
            "https://shop.example.com:8443/",
            "https://shop.example.com@evil.example/",
            "https://evil.example/https://shop.example.com/",
            "//shop.example.com/",
            "/joined",
            "javascript:alert(1)",
            f"{SHOP}/#fragment",
            f"{SHOP}/a b",
            f"{SHOP}\\@evil.example/",
            f"{SHOP}/\n",
        ):
            with (
                self.subTest(url),
                self.assertRaisesRegex(AnsibleFilterError, "no address the client"),
            ):
                returned(url)

    def test_a_path_cannot_climb_out_of_an_allowed_folder(self) -> None:
        below = {"redirectUris": [f"{SHOP}/app/*"]}
        self.assertTrue(returned(f"{SHOP}/app/..x", **below))
        for path in ("app/../admin", "app/%2e%2e/admin", "app/%2E./admin", "app/.."):
            with self.subTest(path), self.assertRaises(AnsibleFilterError):
                returned(f"{SHOP}/{path}", **below)

    def test_a_client_the_deploy_does_not_write_is_refused(self) -> None:
        for client_id in ("", "nobody", "account"):
            with (
                self.subTest(client_id),
                self.assertRaisesRegex(AnsibleFilterError, "invite_client_id"),
            ):
                invite_url.kc_invite_return(CLIENTS, client_id, SHOP, MANAGED)


if __name__ == "__main__":
    unittest.main()
