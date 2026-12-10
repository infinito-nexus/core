from __future__ import annotations

import unittest
import unittest.mock

from ansible.plugins.loader import lookup_loader

from ._helpers import (
    EXTERNAL_ISSUER,
    LOCAL_ISSUER,
    LOCAL_ORIGIN,
    SETTINGS_CLEAR,
    TOKEN_PATH,
    _holds,
    _index,
    _issuer_assert,
    _keycloak_origin,
    _render,
    _Stub,
    _subject_include,
    _task_running,
)


class TestIssuerIsTheLocalKeycloak(unittest.TestCase):
    def _passes(self, client: dict) -> bool:
        task = _issuer_assert()
        real_get = lookup_loader.get

        def get(name, *args, **kwargs):
            if name == "tls":
                return _Stub(_keycloak_origin)
            return real_get(name, *args, **kwargs)

        oidc = {"CLIENT": {"REALM": "infinito", **client}}
        with unittest.mock.patch.object(lookup_loader, "get", side_effect=get):
            local = _render(task["vars"]["wordpress_oidc_local_issuer"], OIDC=oidc)
        return all(
            _holds(condition, OIDC=oidc, wordpress_oidc_local_issuer=local)
            for condition in task["ansible.builtin.assert"]["that"]
        )

    def test_the_issuer_is_checked_before_keycloak_is_asked(self):
        self.assertLess(_index(_issuer_assert()), _index(_subject_include()))

    def test_the_issuer_is_checked_before_wordpress_is_touched(self):
        self.assertLess(_index(_issuer_assert()), _index(_task_running(SETTINGS_CLEAR)))

    def test_only_the_local_keycloak_passes(self):
        for client, passes in (
            (
                {"ISSUER_URL": LOCAL_ISSUER, "TOKEN_URL": LOCAL_ISSUER + TOKEN_PATH},
                True,
            ),
            (
                {
                    "ISSUER_URL": EXTERNAL_ISSUER,
                    "TOKEN_URL": EXTERNAL_ISSUER + TOKEN_PATH,
                },
                False,
            ),
            (
                {"ISSUER_URL": LOCAL_ISSUER, "TOKEN_URL": EXTERNAL_ISSUER + TOKEN_PATH},
                False,
            ),
            (
                {
                    "ISSUER_URL": LOCAL_ORIGIN + "/realms/other",
                    "TOKEN_URL": LOCAL_ORIGIN + "/realms/other" + TOKEN_PATH,
                },
                False,
            ),
        ):
            with self.subTest(client=client):
                self.assertIs(self._passes(client), passes)


if __name__ == "__main__":
    unittest.main()
