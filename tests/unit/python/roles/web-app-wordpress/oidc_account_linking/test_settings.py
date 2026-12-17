# covers: roles/web-app-wordpress/** tests/unit/*/roles/web-app-wordpress/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import copy
import os
import tempfile
import unittest
from pathlib import Path

from utils.cache import base as cache_base
from utils.cache.reset import _reset_cache_for_tests
from utils.cache.yaml import load_yaml_any

from ._helpers import OIDC_VARS, ROLE_VARS, _email_claim_keycloak_emits, _render


class TestSettingsWordPressReceives(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        _reset_cache_for_tests()
        cache_base._reset()
        cwd = str(Path.cwd())
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                os.chdir(tmpdir)
                try:
                    cls._rendered = cls._render_settings()
                finally:
                    os.chdir(cwd)
        finally:
            _reset_cache_for_tests()

    @staticmethod
    def _render_settings() -> dict:
        served = load_yaml_any(str(ROLE_VARS), default_if_missing={})[
            "WORDPRESS_OIDC_SETTINGS"
        ]
        oidc = load_yaml_any(str(OIDC_VARS), default_if_missing={})["defaults_oidc"]
        return _render(
            served,
            application_id="web-app-wordpress",
            applications={"web-app-wordpress": {}},
            OIDC=oidc,
        )

    def _settings(self) -> dict:
        return copy.deepcopy(self._rendered)

    def test_the_email_format_reads_the_claim_keycloak_emits(self):
        self.assertEqual(
            self._settings()["email_format"], "{" + _email_claim_keycloak_emits() + "}"
        )

    def test_no_existing_account_is_linked_by_email_or_user_name(self):
        settings = self._settings()
        self.assertIs(settings["link_existing_users"], False)
        self.assertIs(settings["identify_with_username"], False)

    def test_an_unlinked_identity_still_gets_its_own_account(self):
        self.assertIs(self._settings()["create_if_does_not_exist"], True)


if __name__ == "__main__":
    unittest.main()
