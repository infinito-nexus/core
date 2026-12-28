from __future__ import annotations

import importlib.util
import json
import unittest

from . import PROJECT_ROOT

PLUGIN = "roles/web-app-nextcloud/filter_plugins/nextcloud_oidc_login.py"
CLEARNET = "https://auth.example/realms/main"
ONION = "http://auth.example.onion/realms/main"
FETCHED = {"last_updated_well_known": 1798382000, "last_updated_jwks": 1798382001}

_spec = importlib.util.spec_from_file_location(
    "nextcloud_oidc_login", str(PROJECT_ROOT / PLUGIN)
)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
stale_keys = _module.FilterModule().filters()["nextcloud_oidc_login_stale_keys"]


def _held(**values):
    return {"system": {}, "apps": {"oidc_login": {"enabled": "yes", **values}}}


class TestNextcloudOidcLoginStaleKeys(unittest.TestCase):
    def test_a_document_of_another_issuer_is_read_again(self):
        document = {"issuer": ONION, "authorization_endpoint": f"{ONION}/auth"}
        for kept in (json.dumps(document), document, "<html>502</html>"):
            with self.subTest(kept=kept):
                held = _held(**{"well-known": kept}, **FETCHED)
                self.assertEqual(stale_keys(held, CLEARNET), list(FETCHED))

    def test_the_document_of_the_configured_issuer_stays(self):
        held = _held(**{"well-known": json.dumps({"issuer": CLEARNET})}, **FETCHED)
        self.assertEqual(stale_keys(held, CLEARNET), [])

    def test_only_held_keys_are_deleted(self):
        held = _held(
            **{"well-known": json.dumps({"issuer": ONION})}, last_updated_well_known=1
        )
        self.assertEqual(stale_keys(held, CLEARNET), ["last_updated_well_known"])

    def test_an_app_that_never_signed_anyone_in_holds_nothing(self):
        for config in (
            _held(),
            {"system": [], "apps": []},
            {"system": {}, "apps": {"oidc_login": []}},
        ):
            with self.subTest(config=config):
                self.assertEqual(stale_keys(config, CLEARNET), [])


if __name__ == "__main__":
    unittest.main()
