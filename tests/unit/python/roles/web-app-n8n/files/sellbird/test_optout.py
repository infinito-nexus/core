from __future__ import annotations

import hashlib
import importlib.util
import unittest

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-n8n/files/python/sellbird/optout.py"
BEARER = "z" * 64
CONFIG = {
    "crm": "espocrm",
    "bearers": {"alice": hashlib.sha256(BEARER.encode()).hexdigest()},
}


def _load():
    spec = importlib.util.spec_from_file_location("sellbird_optout", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


optout = _load()


class TestOptOut(unittest.TestCase):
    def test_the_users_bearer_is_authorized_and_gets_the_read_request(self) -> None:
        out = optout.authorize_items(
            [{"json": {"headers": {"authorization": f"Bearer {BEARER}"}}}], CONFIG
        )
        self.assertEqual(out[0]["json"]["status"], 200)
        self.assertEqual(out[0]["json"]["request"]["method"], "GET")
        self.assertIn("emailAddressIsOptedOut", out[0]["json"]["request"]["path"])

    def test_a_missing_or_unknown_bearer_answers_401(self) -> None:
        for headers in (
            {},
            {"Authorization": "Bearer nope"},
            {"Authorization": BEARER},
        ):
            with self.subTest(headers=headers):
                out = optout.authorize_items([{"json": {"headers": headers}}], CONFIG)
                self.assertEqual(out, [{"json": {"status": 401}}])

    def test_espocrm_entries_split_into_addresses_and_domains(self) -> None:
        body = {
            "list": [
                {"emailAddress": "Ada@Example.org"},
                {"emailAddress": "ada@example.org"},
                {"emailAddress": "spam.test"},
                {"emailAddress": None},
            ]
        }
        self.assertEqual(
            optout.opt_out_list("espocrm", body),
            {"addresses": ["ada@example.org"], "domains": ["spam.test"]},
        )

    def test_suitecrm_entries_are_read_from_json_api_attributes(self) -> None:
        body = {"data": [{"attributes": {"email1": "bob@example.org"}}]}
        self.assertEqual(
            optout.format_items([{"json": body}], {"crm": "suitecrm"}),
            [{"json": {"addresses": ["bob@example.org"], "domains": []}}],
        )

    def test_the_read_is_bounded(self) -> None:
        for crm in optout.OPTOUT_PATHS:
            with self.subTest(crm=crm):
                self.assertIn(
                    str(optout.READ_PAGE_SIZE), optout.read_request(crm)["path"]
                )


if __name__ == "__main__":
    unittest.main()
