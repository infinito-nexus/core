from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "hermes_vault_fakes", Path(__file__).with_name("_vault_fakes.py")
)
FAKES = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(FAKES)
VAULT = FAKES.VAULT


class TestShareUpload(FAKES.VaultCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.assertEqual("created", self.vault().init())

    def share(self, path: str) -> dict:
        return json.loads(
            VAULT.handle(
                {"action": "share_upload", "entry": "Shares/upload", "path": path},
                self.vault,
                self.env(),
            )
        )

    def test_stores_password_and_link_and_answers_with_neither(self) -> None:
        answer = self.share(FAKES.SHAREABLE + "/")
        entries = self.stored()
        password = entries["Shares/upload"]["Password"]
        link = entries["Shares/upload-link"]["Password"]
        self.assertEqual(FAKES.SHARE_LINK, link)
        self.assertGreaterEqual(len(password), 32)
        [request] = self.store.shares
        self.assertEqual(
            {
                "api": "true",
                "path": FAKES.SHAREABLE,
                "shareType": "3",
                "permissions": "4",
                "password": password,
            },
            {
                key: request[key]
                for key in ("api", "path", "shareType", "permissions", "password")
            },
        )
        self.assertEqual("1", answer["share_id"])
        self.assertEqual("Shares/upload-link", answer["link_entry"])
        for leaked in (password, link, "share-token-placeholder"):
            self.assertNotIn(leaked, json.dumps(answer))
            self.assertNotIn(leaked, FAKES.read(self.log))

    def test_refuses_a_path_off_the_allowlist_without_a_request(self) -> None:
        answer = self.share("/Documents")
        self.assertIn("not a shareable path", answer["error"])
        self.assertEqual([], self.store.shares)
        self.assertNotIn("Shares/upload", self.stored())

    def test_a_refused_share_stores_nothing_and_names_no_password(self) -> None:
        self.store.share_refusal = 403
        answer = self.share(FAKES.SHAREABLE)
        [request] = self.store.shares
        self.assertIn("HTTP 403", answer["error"])
        self.assertNotIn(request["password"], answer["error"])
        self.assertNotIn("Shares/upload", self.stored())

    def test_a_share_whose_secrets_fail_to_store_is_revoked(self) -> None:
        def refusing(argv: list, stdin: str) -> tuple[int, str, str]:
            if argv[1] == "add":
                return 1, "", "refused"
            return FAKES.fake_keepass(argv, stdin)

        answer = json.loads(
            VAULT.handle(
                {
                    "action": "share_upload",
                    "entry": "Shares/upload",
                    "path": "/Uploads",
                },
                lambda: self.vault(runner=refusing),
                self.env(),
            )
        )
        self.assertIn("keepassxc-cli add failed", answer["error"])
        self.assertEqual([f"/{FAKES.STORE.webdav.SHARES_API}/1"], self.store.unshares)
        self.assertNotIn("Shares/upload", self.stored())


if __name__ == "__main__":
    unittest.main()
