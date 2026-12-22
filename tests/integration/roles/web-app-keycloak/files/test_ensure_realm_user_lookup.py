import json
import os
import shutil
import stat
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

STUB = f"""#!{sys.executable}
import json, os, sys

state_path = os.environ["STUB_STATE"]
state = json.load(open(state_path))
args = sys.argv[1:]
state["calls"].append(args)
fields = dict(a.split("=", 1) for a in args if "=" in a)
if os.environ.get("STUB_FAIL_QUERY") and args[:2] == ["get", "users"] and "q" in fields:
    json.dump(state, open(state_path, "w"))
    sys.exit(1)
if os.environ.get("STUB_FAIL_LINKS") and args[0] == "get" and args[1].endswith(
    "/federated-identity"
):
    json.dump(state, open(state_path, "w"))
    sys.exit(1)
if os.environ.get("STUB_FAIL_RESET") and args[1].endswith("/reset-password"):
    json.dump(state, open(state_path, "w"))
    sys.exit(1)
marks = {{k.split(".", 1)[1]: v for k, v in fields.items() if k.startswith("attributes.")}}
path = args[1].split("/")
owner = next((u for u in state["users"] if len(path) > 2 and u["id"] == path[1]), None)
if os.environ.get("STUB_NOISE") and args[0] == "get":
    print("[0.001s][warning][os,thread] Failed to start the native thread")
if args[0] == "get" and path[0] == "realms":
    print(os.environ.get("STUB_REGISTRATION", "false"))
elif owner is not None and path[2] == "logout":
    owner["sessions"] = 0
elif owner is not None and path[2] == "credentials" and args[0] == "get":
    for factor in owner.get("credentials", []):
        print(",".join([factor["id"], factor["type"]]))
elif owner is not None and path[2] == "credentials" and args[0] == "delete":
    owner["credentials"].remove(next(c for c in owner["credentials"] if c["id"] == path[3]))
elif owner is not None and path[2] == "federated-identity" and args[0] == "get":
    print("\\n".join(owner.get("links", [])))
elif owner is not None and path[2] == "federated-identity" and args[0] == "delete":
    owner["links"].remove(path[3])
elif args[:2] == ["get", "users"]:
    exact = "exact=true" in args
    name = fields["username"]
    wanted = dict([fields["q"].split(":", 1)]) if "q" in fields else {{}}
    for user in state["users"]:
        held = user.get("attributes", {{}})
        if all(held.get(k) == v for k, v in wanted.items()) and (
            (user["username"] == name) if exact else (name in user["username"])
        ):
            verified = str(user.get("emailVerified", False)).lower()
            print(",".join([user["id"], user["username"], user["email"], verified]))
elif args[:2] == ["create", "users"]:
    state["users"].append(
        {{"id": "{NEW_ID}", "username": fields["username"], "email": fields["email"],
          "attributes": marks}}
    )
elif args[0] == "update" and len(path) == 2:
    for user in state["users"]:
        if user["id"] == path[1]:
            user.setdefault("attributes", {{}}).update(marks)
            if "enabled" in fields:
                user["enabled"] = fields["enabled"]
json.dump(state, open(state_path, "w"))
"""


class TestEnsureRealmUserLookup(unittest.TestCase):
    def _run(self, users: list, **extra: str):
        with tempfile.TemporaryDirectory() as tmp:
            stub = Path(tmp) / "kcadm"
            stub.write_text(STUB)
            stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
            state = Path(tmp) / "state.json"
            state.write_text(json.dumps({"users": users, "calls": []}))
            tools = Path(tmp) / "bin"
            tools.mkdir()
            for tool in KEYCLOAK_IMAGE_TOOLS:
                (tools / tool).symlink_to(
                    shutil.which("bash" if tool == "sh" else tool)
                )
            container = Path(tmp) / "container"
            container.write_text(
                f"#!{shutil.which('bash')}\n"
                f"PATH={tools}\n"
                "export PATH\n"
                "shift 2\n"
                'exec sh -c "$@"\n'
            )
            container.chmod(container.stat().st_mode | stat.S_IXUSR)
            env = {
                **os.environ,
                "STUB_STATE": str(state),
                "KEYCLOAK_EXEC_CONTAINER": str(container),
                "KEYCLOAK_KCADM": str(stub),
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
        self.assertEqual(self.users[0]["credentials"], [])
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
