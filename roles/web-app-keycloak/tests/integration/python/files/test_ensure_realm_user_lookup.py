import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-keycloak/files/shell/ensure_realm_user.sh"
BIBER_ID = "11111111-1111-1111-1111-111111111111"
ABIBER_ID = "00000000-0000-0000-0000-000000000000"
NEW_ID = "22222222-2222-2222-2222-222222222222"
MARK = "infinito_managed"
KEYCLOAK_IMAGE_TOOLS = (
    "bash",
    "cat",
    "cut",
    "env",
    "grep",
    "head",
    "id",
    "sed",
    "sh",
    "tail",
    "tr",
)
PASSWORD_ID = "33333333-3333-3333-3333-333333333333"
OTP_ID = "44444444-4444-4444-4444-444444444444"

NEW_PASSWORD_ID = "55555555-5555-5555-5555-555555555555"
FIXTURES = Path(__file__).parent / "fixtures"


class TestEnsureRealmUserLookup(unittest.TestCase):
    def _run(self, users: list, **extra: str):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state.json"
            state.write_text(json.dumps({"users": users, "calls": []}))
            tools = Path(tmp) / "bin"
            tools.mkdir()
            for tool in KEYCLOAK_IMAGE_TOOLS:
                (tools / tool).symlink_to(
                    shutil.which("bash" if tool == "sh" else tool)
                )
            env = {
                **os.environ,
                "STUB_STATE": str(state),
                "STUB_TOOLS": str(tools),
                "STUB_NEW_ID": NEW_ID,
                "STUB_NEW_PASSWORD_ID": NEW_PASSWORD_ID,
                "STUB_REGISTRATION": "false",
                "KEYCLOAK_EXEC_CONTAINER": f"bash {FIXTURES / 'container_tools.sh'}",
                "KEYCLOAK_KCADM": f"{sys.executable} {FIXTURES / '_kcadm_realm.py'}",
                "KEYCLOAK_REALM": "r",
                "KEYCLOAK_USERNAME": "biber",
                "KEYCLOAK_EMAIL": "b@x.org",
                "KEYCLOAK_MANAGED_ATTRIBUTE": MARK,
                **extra,
            }
            result = subprocess.run(
                ["bash", str(SCRIPT)],
                input='{"type":"password","value":"pw"}\n',
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            with state.open(encoding="utf-8") as fh:
                final = json.load(fh)
            self.users = final["users"]
            return result, final["calls"]

    def _marked(self, user_id: str) -> bool:
        user = next(u for u in self.users if u["id"] == user_id)
        return user.get("attributes", {}).get(MARK) == "true"

    @staticmethod
    def _touched(calls: list) -> list:
        return [c[1] for c in calls if c[0] == "update"]

    def _assert_aborted_at(self, result, calls: list, verb: str, path: str) -> None:
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls[-1][:2], [verb, path])

    def _assert_biber_updated_in_place(self, users: list) -> None:
        result, calls = self._run(users)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(c[:2] == ["create", "users"] for c in calls))
        touched = self._touched(calls)
        self.assertTrue(touched)
        self.assertTrue(all(BIBER_ID in path for path in touched))

    def test_substring_match_is_never_adopted(self) -> None:
        other = {"id": ABIBER_ID, "username": "abiber", "email": "b@x.org"}
        result, calls = self._run([other])
        self.assertEqual(result.returncode, 0, result.stderr)
        touched = self._touched(calls)
        self.assertTrue(touched)
        self.assertTrue(all(ABIBER_ID not in path for path in touched))
        self.assertTrue(any(c[:2] == ["create", "users"] for c in calls))
        self.assertTrue(all(NEW_ID in path for path in touched))
        self.assertTrue(self._marked(NEW_ID))
        self.assertFalse(self._marked(ABIBER_ID))

    def test_exact_match_with_inventory_email_is_updated_case_insensitively(
        self,
    ) -> None:
        users = [
            {"id": ABIBER_ID, "username": "abiber", "email": "a@x.org"},
            {"id": BIBER_ID, "username": "biber", "email": "B@X.org"},
        ]
        self._assert_biber_updated_in_place(users)
        self.assertTrue(self._marked(BIBER_ID))

    def test_marked_account_keeps_a_confirmed_new_email(self) -> None:
        users = [
            {
                "id": BIBER_ID,
                "username": "biber",
                "email": "new@x.org",
                "attributes": {MARK: "true"},
            }
        ]
        self._assert_biber_updated_in_place(users)
        self.assertEqual(self.users[0]["email"], "new@x.org")

    def test_adopting_an_unmarked_account_ends_its_sessions_and_links(self) -> None:
        users = [
            {
                "id": BIBER_ID,
                "username": "biber",
                "email": "b@x.org",
                "sessions": 2,
                "links": ["github", "google"],
            }
        ]
        result, _ = self._run(users)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.users[0]["sessions"], 0)
        self.assertEqual(self.users[0]["links"], [])
        self.assertTrue(self._marked(BIBER_ID))

    def test_a_marked_account_keeps_its_sessions_and_links(self) -> None:
        users = [
            {
                "id": BIBER_ID,
                "username": "biber",
                "email": "b@x.org",
                "attributes": {MARK: "true"},
                "sessions": 2,
                "links": ["github"],
            }
        ]
        result, _ = self._run(users)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.users[0]["sessions"], 2)
        self.assertEqual(self.users[0]["links"], ["github"])

    def test_a_failing_marker_lookup_aborts_before_touching_the_account(self) -> None:
        users = [
            {
                "id": BIBER_ID,
                "username": "biber",
                "email": "b@x.org",
                "attributes": {MARK: "true"},
                "sessions": 2,
                "links": ["github"],
            }
        ]
        result, calls = self._run(users, STUB_FAIL_QUERY="1")
        self._assert_aborted_at(result, calls, "get", "users")
        self.assertIn(f"q={MARK}:true", calls[-1])
        self.assertEqual(self.users[0]["sessions"], 2)
        self.assertEqual(self.users[0]["links"], ["github"])
        self.assertEqual(self._touched(calls), [])

    def test_a_failing_link_listing_aborts_before_marking_the_account(self) -> None:
        users = [
            {
                "id": BIBER_ID,
                "username": "biber",
                "email": "b@x.org",
                "sessions": 2,
                "links": ["github"],
            }
        ]
        result, calls = self._run(users, STUB_FAIL_LINKS="1")
        self._assert_aborted_at(
            result, calls, "get", f"users/{BIBER_ID}/federated-identity"
        )
        self.assertEqual(self.users[0]["links"], ["github"])
        self.assertFalse(self._marked(BIBER_ID))
        self.assertEqual(self.users[0]["enabled"], "false")

    def test_adoption_locks_the_account_before_ending_its_sessions(self) -> None:
        users = [
            {
                "id": BIBER_ID,
                "username": "biber",
                "email": "b@x.org",
                "sessions": 2,
                "links": ["github"],
            }
        ]
        result, calls = self._run(users)
        self.assertEqual(result.returncode, 0, result.stderr)
        steps = [
            " ".join(
                c[:2] + [a for a in c if a.startswith(("enabled=", "attributes."))]
            )
            for c in calls
        ]

        def first(prefix: str) -> int:
            return next(i for i, s in enumerate(steps) if s.startswith(prefix))

        disable = first(f"update users/{BIBER_ID} enabled=false")
        reset = first(f"update users/{BIBER_ID}/reset-password")
        unlink = first(f"delete users/{BIBER_ID}/federated-identity/github")
        logout = first(f"create users/{BIBER_ID}/logout")
        mark = first(f"update users/{BIBER_ID} enabled=true")
        self.assertEqual(
            sorted([disable, reset, unlink, logout, mark]),
            [disable, reset, unlink, logout, mark],
        )
        self.assertIn(f"attributes.{MARK}=true", steps[mark])
        self.assertEqual(sum("reset-password" in s for s in steps), 1)

    def test_adoption_removes_every_credential_but_the_password(self) -> None:
        users = [
            {
                "id": BIBER_ID,
                "username": "biber",
                "email": "b@x.org",
                "credentials": [
                    {"id": PASSWORD_ID, "type": "password"},
                    {"id": OTP_ID, "type": "otp"},
                ],
            }
        ]
        result, _ = self._run(users)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.users[0]["credentials"], [{"id": PASSWORD_ID, "type": "password"}]
        )
        self.assertEqual(self.users[0]["password"], "pw")

    def test_an_account_adopted_without_a_password_keeps_the_new_one(self) -> None:
        users = [{"id": BIBER_ID, "username": "biber", "email": "b@x.org"}]
        result, _ = self._run(users)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.users[0]["credentials"], [{"id": NEW_PASSWORD_ID, "type": "password"}]
        )
        self.assertEqual(self.users[0]["password"], "pw")

    def test_kcadm_noise_does_not_block_adoption_in_a_closed_realm(self) -> None:
        users = [
            {
                "id": BIBER_ID,
                "username": "biber",
                "email": "b@x.org",
                "links": ["github"],
                "credentials": [{"id": OTP_ID, "type": "otp"}],
            }
        ]
        result, _ = self._run(users, STUB_NOISE="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.users[0]["links"], [])
        self.assertEqual(
            self.users[0]["credentials"], [{"id": NEW_PASSWORD_ID, "type": "password"}]
        )
        self.assertTrue(self._marked(BIBER_ID))

    def test_an_unverified_account_is_refused_while_registration_is_open(
        self,
    ) -> None:
        users = [
            {
                "id": BIBER_ID,
                "username": "biber",
                "email": "b@x.org",
                "sessions": 2,
                "links": ["github"],
            }
        ]
        result, calls = self._run(users, STUB_REGISTRATION="true")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing to adopt", result.stderr)
        self.assertEqual(self._touched(calls), [])
        self.assertEqual(self.users[0]["links"], ["github"])
        self.assertFalse(self._marked(BIBER_ID))

    def test_a_verified_account_is_adopted_while_registration_is_open(
        self,
    ) -> None:
        users = [
            {
                "id": BIBER_ID,
                "username": "biber",
                "email": "b@x.org",
                "emailVerified": True,
                "sessions": 2,
                "links": ["github"],
            }
        ]
        result, _ = self._run(users, STUB_REGISTRATION="true")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.users[0]["links"], [])
        self.assertTrue(self._marked(BIBER_ID))

    def test_a_failing_password_reset_leaves_the_adopted_account_locked(
        self,
    ) -> None:
        users = [
            {
                "id": BIBER_ID,
                "username": "biber",
                "email": "b@x.org",
                "sessions": 2,
                "links": ["github"],
            }
        ]
        result, calls = self._run(users, STUB_FAIL_RESET="1")
        self._assert_aborted_at(
            result, calls, "update", f"users/{BIBER_ID}/reset-password"
        )
        self.assertEqual(self.users[0]["enabled"], "false")
        self.assertFalse(self._marked(BIBER_ID))

    def test_squatted_account_with_foreign_email_is_refused(self) -> None:
        users = [{"id": BIBER_ID, "username": "biber", "email": "evil@x.org"}]
        result, calls = self._run(users)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing to adopt", result.stderr)
        self.assertEqual(self._touched(calls), [])
        self.assertFalse(any("reset-password" in " ".join(c) for c in calls))

    def test_account_without_email_is_refused(self) -> None:
        users = [{"id": BIBER_ID, "username": "biber", "email": ""}]
        result, calls = self._run(users)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing to adopt", result.stderr)
        self.assertEqual(self._touched(calls), [])


if __name__ == "__main__":
    unittest.main()
