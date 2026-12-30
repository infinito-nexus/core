from __future__ import annotations

import io
import json
import tempfile
import unittest
import unittest.mock as mock
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from ._semaphore_fake import (
    PYTHON_DIR,
    SUSPENSION_REFUSALS,
    WORKSPACE_ID,
    FakeSemaphore,
)

ALICE = "a1111111-0000-4000-8000-000000000001"
DAVE = "d1111111-0000-4000-8000-000000000004"
ERIN = "e1111111-0000-4000-8000-000000000005"
MEMBERS = (
    (ALICE, "alice", ["Owner"]),
    ("b1111111-0000-4000-8000-000000000002", "bob", ["Viewer"]),
    ("c1111111-0000-4000-8000-000000000003", "carol", ["Billing"]),
    (DAVE, "dave", ["Operator", "Viewer"]),
)
ADMIN_MEMBER = (ERIN, "erin", ["Admin"])


def load_members():
    """Returns:
    The module ``files/python/semaphore_members.py``.
    """
    spec = spec_from_file_location(
        "semaphore_members", str(PYTHON_DIR / "semaphore_members.py")
    )
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def roster(*members):
    """Args:
    members: ``(id, username, groups)`` of each member.

    Returns:
        A roster as ``members.py settle`` writes it.
    """
    return {
        "workspace": WORKSPACE_ID,
        "members": [
            {
                "id": member_id,
                "username": username,
                "email": f"{username}@example.org",
                "emailVerified": True,
                "enabled": True,
                "groups": groups,
            }
            for member_id, username, groups in members
        ],
    }


def runners(roles):
    """Args:
    roles: ``{username: project role}``.

    Returns:
        The sorted usernames that may start a task.
    """
    return sorted(name for name, role in roles.items() if role == "task_runner")


class MembersSyncTests(unittest.TestCase):
    def setUp(self):
        self.members = load_members()
        self.api = FakeSemaphore(self.members.SyncError)
        self.project_id = self.api.add_project(f"ws-{WORKSPACE_ID}")["id"]
        self.api.users.append({"id": 2, "username": "store", "admin": False})
        self.api.members[self.project_id][2] = "manager"
        self.roster = roster(*MEMBERS)
        self.log = []

    def sync(self, sync=None, suspended=False):
        before = len(self.api.writes)
        (sync or self.members.sync)(
            self.api,
            WORKSPACE_ID,
            self.project_id,
            self.roster,
            suspended,
            {"store"},
            self.log.append,
        )
        return self.api.writes[before:]

    def roles(self):
        return {
            self.api.username(uid): role
            for uid, role in self.api.members[self.project_id].items()
        }

    def failing_after(self, count):
        call = self.api.call
        state = {"writes": 0}

        def failing(method, path, body=None):
            if method != "GET":
                state["writes"] += 1
                if state["writes"] > count:
                    raise self.members.SyncError(f"{method} {path}: HTTP 502")
            return call(method, path, body)

        return failing

    def test_sync_finishes_after_a_failure_midway(self):
        original = self.api.call
        self.api.call = self.failing_after(3)
        with self.assertRaises(self.members.SyncError):
            self.sync()
        self.api.call = original
        self.assertTrue(self.sync())
        self.assertEqual(
            self.roles(),
            {
                "breakglass-admin": "owner",
                "store": "manager",
                "alice": "task_runner",
                "bob": "guest",
                "dave": "task_runner",
            },
        )
        self.assertEqual(self.sync(), [])

    def test_sync_finishes_after_a_failure_at_each_write(self):
        steps = len(self.sync())
        self.assertGreater(steps, 0)
        expected = self.roles()
        for step in range(steps):
            with self.subTest(step=step):
                self.setUp()
                original = self.api.call
                self.api.call = self.failing_after(step)
                with self.assertRaises(self.members.SyncError):
                    self.sync()
                self.api.call = original
                self.sync()
                self.assertEqual(self.roles(), expected)
                self.assertEqual(self.sync(), [])

    def test_negative_control_a_whole_list_sync_writes_again(self):
        def whole_list(api, workspace, project_id, roster, suspended, keep, log):
            users = {u["username"]: u for u in api.call("GET", "/users")}
            for member, role in self.members.desired_roles(roster, suspended).values():
                user_id = self.members.semaphore_user(api, member, users, log)
                api.call(
                    "POST",
                    f"/project/{project_id}/users",
                    {"user_id": user_id, "role": role},
                )

        for suspended in (False, True):
            with self.subTest(suspended=suspended):
                self.sync(whole_list, suspended)
                self.assertNotEqual(self.sync(whole_list, suspended), [])

    def test_a_suspended_sync_gives_every_mapped_member_guest(self):
        self.roster = roster(*MEMBERS, ADMIN_MEMBER)
        self.sync()
        self.assertEqual(runners(self.roles()), ["alice", "dave", "erin"])
        self.log.clear()
        self.assertTrue(self.sync(suspended=True))
        self.assertEqual(
            self.roles(),
            {
                "breakglass-admin": "owner",
                "store": "manager",
                "alice": "guest",
                "bob": "guest",
                "dave": "guest",
                "erin": "guest",
            },
        )
        self.assertEqual(
            self.log,
            [
                f"semaphore workspace={WORKSPACE_ID} user={member} role=guest"
                for member in (ALICE, DAVE, ERIN)
            ],
        )
        self.assertEqual(self.sync(suspended=True), [])
        self.sync(suspended=False)
        self.assertEqual(runners(self.roles()), ["alice", "dave", "erin"])
        self.assertEqual(self.roles()["bob"], "guest")
        self.assertNotIn("carol", self.roles())

    def test_negative_control_a_sync_that_drops_the_flag_keeps_task_runner(self):
        def unsuspended(api, workspace, project_id, roster, suspended, keep, log):
            self.members.sync(api, workspace, project_id, roster, False, keep, log)

        self.roster = roster(*MEMBERS, ADMIN_MEMBER)
        self.sync(unsuspended, suspended=True)
        self.assertEqual(runners(self.roles()), ["alice", "dave", "erin"])

    def test_remove_takes_only_the_leaving_member_out(self):
        self.sync()
        self.members.remove_role(
            self.api, WORKSPACE_ID, self.project_id, "bob", {"store"}, lambda line: None
        )
        self.assertNotIn("bob", self.roles())
        self.assertIn("alice", self.roles())
        before = len(self.api.writes)
        for username in ("store", "breakglass-admin", None):
            self.members.remove_role(
                self.api,
                WORKSPACE_ID,
                self.project_id,
                username,
                {"store"},
                lambda line: None,
            )
        self.assertEqual(self.api.writes[before:], [])


class MembersMainTests(unittest.TestCase):
    def setUp(self):
        self.members = load_members()
        self.api = FakeSemaphore(self.members.SyncError)
        self.project_id = self.api.add_project(f"ws-{WORKSPACE_ID}")["id"]
        self.api.users.append({"id": 2, "username": "store", "admin": False})
        self.api.members[self.project_id][2] = "manager"
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.roster_file = Path(scratch.name) / "roster.json"
        self.roster_file.write_text(json.dumps(roster(MEMBERS[0])), encoding="utf-8")
        self.connections = []
        self.members.connect = self.connect
        self.members.mint = lambda connection, env: "token"
        self.members.revoke = lambda connection, token: None
        self.members.workspace_project = lambda connection, workspace: self.project_id
        self.members.Api = lambda root, token: self.api

    def connect(self, env):
        self.connections.append(env["WORKSPACE"])
        return mock.Mock()

    def main(self, suspended):
        env = {
            "WORKSPACE": WORKSPACE_ID,
            "WORKSPACE_SUSPENDED": suspended,
            "SEMAPHORE_API_URL": "http://127.0.0.1:3000/api",
            "SEMAPHORE_STORE_USERNAME": "store",
        }
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.members.main(
                ["sync", str(self.roster_file)],
                {k: v for k, v in env.items() if v is not None},
            )
        return code, out.getvalue(), err.getvalue()

    def test_main_refuses_a_missing_or_malformed_flag_before_any_call(self):
        for value, _ in SUSPENSION_REFUSALS:
            with self.subTest(value=value):
                code, _, err = self.main(value)
                self.assertEqual(code, 2)
                self.assertIn("WORKSPACE_SUSPENDED is missing or malformed", err)
                self.assertEqual(self.connections, [])
                self.assertEqual(self.api.writes, [])

    def test_main_hands_the_flag_to_the_sync(self):
        cases = (("false", "task_runner"), ("true", "guest"), ("false", "task_runner"))
        for value, role in cases:
            with self.subTest(value=value):
                code, out, err = self.main(value)
                self.assertEqual(code, 0, err)
                self.assertIn(
                    f"semaphore workspace={WORKSPACE_ID} user={ALICE} role={role}",
                    out.splitlines(),
                )
        self.assertEqual(self.connections, [WORKSPACE_ID] * 3)


if __name__ == "__main__":
    unittest.main()
