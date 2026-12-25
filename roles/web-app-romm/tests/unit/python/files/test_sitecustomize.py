import asyncio
import importlib
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from . import load_script

BREAKGLASS = "romm-breakglass"
CLAIM = "groups"
SECRET = "example"
ENVIRON = {
    "OIDC_ENABLED": "true",
    "ROMM_ADMIN_USERNAME": BREAKGLASS,
    "OIDC_CLAIM_ROLES": CLAIM,
}


class RefusedError(Exception):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code = status_code


def fake_romm():
    """
    Returns:
        A stand-in for RomM's ``handler.auth.base_handler`` in which every
        account signs in with the same password.
    """

    class AuthHandler:
        def __init__(self):
            self.written = []

        def authenticate_user(self, username, password):
            if password != SECRET:
                return None
            return types.SimpleNamespace(username=username.lower())

        async def apply_user_update(self, user_id, data, revoke_sessions_for=None):
            self.written.append((user_id, data, revoke_sessions_for))

    class OpenIDHandler:
        async def _with_userinfo_endpoint_claims(self, token, id_claims):
            return id_claims

    return types.SimpleNamespace(
        AuthHandler=AuthHandler, OpenIDHandler=OpenIDHandler, HTTPException=RefusedError
    )


class RommServiceRulesTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_script("sitecustomize")

    def guarded_romm(self):
        romm = fake_romm()
        self.mod.guards_of(ENVIRON)["handler.auth.base_handler"](romm)
        return romm

    def test_only_the_break_glass_account_signs_in_with_a_password(self):
        auth = self.guarded_romm().AuthHandler()

        self.assertEqual(
            auth.authenticate_user("Romm-Breakglass", SECRET).username, BREAKGLASS
        )
        self.assertIsNone(auth.authenticate_user("ada", SECRET))
        self.assertIsNone(auth.authenticate_user(BREAKGLASS, "wrong"))

    def test_the_services_write_no_password_but_every_other_field(self):
        auth = self.guarded_romm().AuthHandler()

        with self.assertRaises(RefusedError) as refused:
            asyncio.run(auth.apply_user_update(1, {"hashed_password": "x"}))
        asyncio.run(
            auth.apply_user_update(1, {"enabled": False}, revoke_sessions_for="ada")
        )

        self.assertEqual(refused.exception.status_code, 403)
        self.assertEqual(auth.written, [(1, {"enabled": False}, "ada")])

    def test_a_person_without_a_group_claim_counts_as_a_member_of_no_group(self):
        handler = self.guarded_romm().OpenIDHandler()

        def claims(given):
            return asyncio.run(handler._with_userinfo_endpoint_claims({}, given))

        self.assertEqual(claims({"sub": "a"}), {"sub": "a", CLAIM: []})
        self.assertEqual(claims({CLAIM: ["/roles/x"]}), {CLAIM: ["/roles/x"]})

    def test_without_sso_the_passwords_of_romm_stay_as_they_are(self):
        self.assertNotIn(
            "handler.auth.base_handler",
            self.mod.guards_of({**ENVIRON, "OIDC_ENABLED": "false"}),
        )

    def test_the_heartbeat_names_no_platform_and_keeps_the_folder_handler(self):
        class Folders:
            async def get_platforms(self):
                return ["gb", "nes"]

            def library_structure_exists(self):
                return True

        heartbeat = types.SimpleNamespace(fs_platform_handler=Folders())
        self.mod.guards_of({**ENVIRON, "OIDC_ENABLED": "false"})["endpoints.heartbeat"](
            heartbeat
        )

        folders = heartbeat.fs_platform_handler
        self.assertEqual(asyncio.run(folders.get_platforms()), [])
        self.assertTrue(folders.library_structure_exists())

    def test_the_rule_applies_right_after_the_import_of_its_module_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "romm_guarded.py").write_text("value = 1\n")
            (Path(folder) / "romm_other.py").write_text("value = 1\n")
            finder = self.mod.GuardFinder(
                {"romm_guarded": lambda module: setattr(module, "value", 2)}
            )
            with (
                patch.object(sys, "path", [folder, *sys.path]),
                patch.object(sys, "meta_path", [finder, *sys.meta_path]),
                patch.dict(sys.modules),
            ):
                importlib.invalidate_caches()
                values = [
                    importlib.import_module(name).value
                    for name in ("romm_guarded", "romm_other")
                ]

        self.assertEqual(values, [2, 1])


if __name__ == "__main__":
    unittest.main()
