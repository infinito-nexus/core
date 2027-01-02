from __future__ import annotations

import contextlib
import io
import unittest

from .test_members import ALICE, BOB, CAROL, OTHER_WS, WS, Harness

HOLDERS = "workspace.direct"


class TestDirectRoles(unittest.TestCase):
    def setUp(self) -> None:
        self.h = Harness()
        self.h.task("add", WORKSPACE_MEMBER=ALICE)

    def direct(self, user_id: str) -> set[str]:
        """
        Args:
            user_id: a user.

        Returns:
            The client roles the user holds without a group.
        """
        return self.h.kc.direct_roles.get(user_id, set())

    def in_directory(self, user_id: str) -> None:
        """
        Args:
            user_id: a user whose account a directory holds from now on.
        """
        self.h.kc.users[user_id]["federationLink"] = "ldap"

    def test_each_action_keeps_the_direct_role_equal_to_the_group(self) -> None:
        self.assertEqual(self.direct(ALICE), {f"{WS}:Owner"})
        self.h.member(BOB, "Admin")
        self.h.task("sync")
        self.assertEqual(self.direct(BOB), {f"{WS}:Admin"})
        self.h.task("role", WORKSPACE_MEMBER=BOB, WORKSPACE_ROLE="Viewer")
        self.assertEqual(self.direct(BOB), {f"{WS}:Viewer"})
        self.h.task("remove", WORKSPACE_MEMBER=BOB)
        self.assertEqual(self.direct(BOB), set())
        self.assertEqual(self.direct(ALICE), {f"{WS}:Owner"})

    def test_a_second_sync_writes_nothing(self) -> None:
        self.h.member(BOB, "Admin")
        self.h.task("sync")
        self.h.task("sync")
        self.assertEqual(self.h.writes_per_task[-1], 0)

    def test_a_role_group_left_by_hand_takes_the_direct_role_along(self) -> None:
        self.h.member(BOB, "Admin")
        self.h.task("sync")
        self.h.kc.group_members[self.h.group("Admin")].discard(BOB)
        self.h.task("sync")
        self.assertEqual(self.direct(BOB), set())

    def test_a_directory_account_gets_no_direct_role(self) -> None:
        self.in_directory(BOB)
        self.in_directory(CAROL)
        self.h.member(BOB, "Admin")
        self.h.member(CAROL)
        self.h.kc.direct_roles[BOB] = {f"{WS}:Admin"}
        self.h.task("role", WORKSPACE_MEMBER=CAROL, WORKSPACE_ROLE="Viewer")
        self.assertEqual(self.h.roles(CAROL), ["Viewer"])
        self.assertEqual((self.direct(BOB), self.direct(CAROL)), (set(), set()))
        fresh = Harness()
        fresh.kc.users[ALICE]["federationLink"] = "ldap"
        fresh.task("add", WORKSPACE_MEMBER=ALICE)
        self.assertEqual(fresh.roles(ALICE), ["Owner"])
        given = [path for _, path, _ in fresh.kc.writes if ALICE in path]
        self.assertFalse([path for path in given if "role-mappings" in path])

    def test_the_role_in_another_workspace_stays(self) -> None:
        self.h.member(BOB, "Admin")
        self.h.kc.direct_roles[BOB] = {f"{OTHER_WS}:Owner", f"{WS}:Admin"}
        self.h.task("remove", WORKSPACE_MEMBER=BOB)
        self.assertEqual(self.direct(BOB), {f"{OTHER_WS}:Owner"})

    def test_a_group_that_maps_the_role_of_another_workspace_gives_nothing(
        self,
    ) -> None:
        self.h.member(BOB, "Admin")
        for group in self.h.kc.org_groups[self.h.org].values():
            if group["name"] == "Admin":
                group["clientRoles"] = {"workspaces": [f"{OTHER_WS}:Admin"]}
        with contextlib.redirect_stderr(io.StringIO()) as log:
            self.h.task("sync")
        self.assertIn(f"user={BOB} got no role", log.getvalue())
        self.assertEqual(self.direct(BOB), set())

    def removed_in_the_console(self, user_id: str) -> None:
        """
        Args:
            user_id: a member whose membership ends without the task.
        """
        del self.h.kc.memberships[self.h.org][user_id]
        for group in self.h.kc.org_groups[self.h.org].values():
            self.h.kc.group_members[group["id"]].discard(user_id)

    def test_whoever_left_in_the_console_loses_the_role_with_any_task(self) -> None:
        for action, values in (
            ("sync", {}),
            ("remove", {"WORKSPACE_MEMBER": BOB}),
            ("role", {"WORKSPACE_MEMBER": ALICE, "WORKSPACE_ROLE": "Owner"}),
        ):
            with self.subTest(action=action):
                self.h.member(BOB, "Admin")
                self.h.task("sync")
                self.h.kc.direct_roles[BOB] |= {f"{OTHER_WS}:Viewer"}
                self.removed_in_the_console(BOB)
                self.assertEqual(self.h.task(action, **values)[0], 0)
                self.assertEqual(self.direct(BOB), {f"{OTHER_WS}:Viewer"})
                self.assertEqual(self.direct(ALICE), {f"{WS}:Owner"})

    def test_an_account_that_is_gone_stops_no_task(self) -> None:
        self.h.member(BOB, "Admin")
        self.h.task("sync")
        self.removed_in_the_console(BOB)
        del self.h.kc.users[BOB]
        self.assertEqual(self.h.task("sync")[0], 0)
        self.h.task("sync")
        self.assertEqual(self.h.writes_per_task[-1], 0)

    def test_a_broken_role_group_costs_its_own_members_alone(self) -> None:
        self.h.member(BOB, "Admin")
        self.h.member(CAROL, "Viewer")
        for group in self.h.kc.org_groups[self.h.org].values():
            if group["name"] == "Admin":
                group["clientRoles"] = {}
        with contextlib.redirect_stderr(io.StringIO()) as log:
            status, _ = self.h.task("sync")
        self.assertEqual((status, self.direct(BOB)), (0, set()))
        self.assertEqual(self.direct(CAROL), {f"{WS}:Viewer"})
        self.assertIn(f"user={BOB} got no role", log.getvalue())
        self.assertTrue(self.h.roster.exists())

    def test_nobody_keeps_a_higher_role_when_the_new_group_is_broken(self) -> None:
        self.h.member(BOB, "Admin")
        self.h.task("sync")
        for group in self.h.kc.org_groups[self.h.org].values():
            if group["name"] == "Viewer":
                group["clientRoles"] = {}
        with contextlib.redirect_stderr(io.StringIO()):
            self.h.task("role", WORKSPACE_MEMBER=BOB, WORKSPACE_ROLE="Viewer")
        self.assertEqual(self.direct(BOB), set())
        self.h.kc.direct_roles[BOB] = {f"{WS}:Admin"}
        self.h.kc.group_members[self.h.group("Admin")].discard(BOB)
        self.h.kc.group_members[self.h.group("Viewer")].add(BOB)
        with contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(self.h.task("sync")[0], 0)
        self.assertEqual(self.direct(BOB), set())
        self.assertIn(f"user={BOB} got no role", log.getvalue())

    def test_a_task_that_ends_after_it_gave_a_role_leaves_nobody_unnamed(self) -> None:
        self.h.member(CAROL)
        values = {"WORKSPACE_MEMBER": CAROL, "WORKSPACE_ROLE": "Admin"}
        self.h.phase("prepare", self.h.env("role", WS, **values))
        self.assertEqual(self.direct(CAROL), {f"{WS}:Admin"})
        self.removed_in_the_console(CAROL)
        self.h.task("sync")
        self.assertEqual(self.direct(CAROL), set())
        self.assertEqual(self.direct(ALICE), {f"{WS}:Owner"})

    def test_an_account_deleted_during_the_task_holds_up_no_other(self) -> None:
        self.h.member(BOB, "Admin")
        self.h.member(CAROL, "Viewer")
        asked = self.h.kc.call

        def call(method, path, *rest, **options):
            if path == f"users/{BOB}/role-mappings":
                self.h.kc.users.pop(BOB, None)
            return asked(method, path, *rest, **options)

        self.h.kc.call = call
        with contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(self.h.task("sync")[0], 0)
        self.assertEqual(self.direct(CAROL), {f"{WS}:Viewer"})
        self.assertIn(f"user={BOB} got no role", log.getvalue())

    def test_a_name_in_the_list_that_is_no_id_reaches_no_address(self) -> None:
        attributes = self.h.kc.orgs[self.h.org]["attributes"]
        attributes[HOLDERS] = [ALICE, "../../realm"]
        self.assertEqual(self.h.task("sync")[0], 0)
        self.assertEqual([p for p in self.h.kc.reads if "../" in p], [])
        attributes = self.h.kc.orgs[self.h.org]["attributes"]
        self.assertEqual(attributes[HOLDERS], [ALICE])

    def test_remove_withdraws_the_right_before_anything_else(self) -> None:
        self.h.member(BOB, "Admin")
        self.h.task("sync")
        before = len(self.h.kc.writes)
        self.h.task("remove", WORKSPACE_MEMBER=BOB)
        method, path, sent = self.h.kc.writes[before]
        self.assertEqual(
            (method, [r["name"] for r in sent]), ("DELETE", [f"{WS}:Admin"])
        )
        self.assertIn(f"users/{BOB}/role-mappings/", path)

    def test_a_changed_role_is_given_before_the_old_one_is_taken(self) -> None:
        self.h.member(BOB, "Admin")
        self.h.task("sync")
        before = len(self.h.kc.writes)
        self.h.task("role", WORKSPACE_MEMBER=BOB, WORKSPACE_ROLE="Viewer")
        steps = [
            (method, sent[0]["name"])
            for method, path, sent in self.h.kc.writes[before:]
            if "/role-mappings/" in path
        ]
        self.assertEqual(steps, [("POST", f"{WS}:Viewer"), ("DELETE", f"{WS}:Admin")])

    def test_a_rerun_finishes_a_removal_that_failed_at_any_write(self) -> None:
        self.h.member(BOB, "Admin")
        self.h.task("sync")
        self.h.task("remove", WORKSPACE_MEMBER=BOB)
        writes = self.h.writes_per_task[-1]
        self.assertGreater(writes, 2)
        for failing in range(writes):
            with self.subTest(failing=failing):
                fresh = Harness()
                fresh.task("add", WORKSPACE_MEMBER=ALICE)
                fresh.member(BOB, "Admin")
                fresh.task("sync")
                fresh.kc.fail_at = len(fresh.kc.writes) + failing
                status, _ = fresh.task("remove", WORKSPACE_MEMBER=BOB)
                self.assertEqual(status, 1)
                status, _ = fresh.task("remove", WORKSPACE_MEMBER=BOB)
                self.assertEqual(status, 0)
                self.assertEqual(fresh.kc.direct_roles[BOB], set())
                self.assertNotIn(BOB, fresh.kc.memberships[fresh.org])


if __name__ == "__main__":
    unittest.main()
