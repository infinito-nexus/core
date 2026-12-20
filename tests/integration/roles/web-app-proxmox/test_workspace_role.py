from __future__ import annotations

import importlib
import unittest

from .files._fake_pve import PERL, run_script

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-proxmox.test_workspace_role"
)
PROXMOX = _unit.PROXMOX
ROLES = _unit.ROLES
SCRIPT = _unit.SCRIPT
SECRET = _unit.SECRET
TOKEN = _unit.TOKEN
USER = _unit.USER
WORKSPACE = _unit.WORKSPACE
_converged = _unit._converged
_empty = _unit._empty
_env = _unit._env
_methods = _unit._methods
_result = _unit._result
proxmox_workspace_acls = _unit.proxmox_workspace_acls


@unittest.skipUnless(PERL, "perl is not installed")
class TestWorkspaceScript(unittest.TestCase):
    def _apply(self, state: dict, stored: str = "1"):
        return run_script(
            SCRIPT,
            state,
            _env("apply", stored),
            {
                "PVE::API2::User->generate_token": {
                    "value": SECRET,
                    "full-tokenid": TOKEN,
                }
            },
        )

    def test_apply_creates_pool_user_token_and_acls(self):
        run = self._apply(_empty(), stored="0")
        self.assertEqual(run.returncode, 0, run.stderr)
        methods = _methods(run)
        self.assertEqual(methods.count("Role->create_role"), len(ROLES))
        self.assertIn("Pool->create_pool", methods)
        self.assertIn("User->create_user", methods)
        token = next(
            call for call in run.calls if call["method"].endswith("generate_token")
        )
        self.assertEqual(token["param"]["privsep"], 1)
        self.assertEqual(token["param"]["userid"], USER)
        grants = [
            call["param"] for call in run.calls if call["method"].endswith("update_acl")
        ]
        acls = proxmox_workspace_acls(WORKSPACE, PROXMOX["workspaces"])
        self.assertEqual(len(grants), 2 * len(acls))
        self.assertEqual(
            {g.get("users") or g.get("tokens") for g in grants}, {USER, TOKEN}
        )
        self.assertEqual(
            _result(run), {"workspace": WORKSPACE, "token": TOKEN, "secret": SECRET}
        )
        self.assertNotIn(SECRET, "\n".join(run.stdout.splitlines()[:-1]) + run.stderr)

    def test_a_second_apply_changes_nothing_and_keeps_the_token(self):
        run = self._apply(_converged())
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.calls, [])
        self.assertNotIn("[CHANGED]", run.stdout)
        self.assertIsNone(_result(run)["secret"])

    def test_a_token_whose_secret_openbao_lost_is_issued_anew(self):
        run = self._apply(_converged(), stored="0")
        self.assertEqual(_methods(run), ["User->remove_token", "User->generate_token"])
        self.assertEqual(_result(run)["secret"], SECRET)

    def test_a_stray_acl_is_revoked(self):
        state = _converged()
        state["user.cfg"]["acl_root"]["children"]["vms"]["children"]["100"] = {
            "tokens": {TOKEN: {"InfinitoWorkspace": 1}}
        }
        run = self._apply(state)
        self.assertEqual(
            [call["param"] for call in run.calls],
            [
                {
                    "path": "/vms/100",
                    "roles": "InfinitoWorkspace",
                    "tokens": TOKEN,
                    "delete": 1,
                }
            ],
        )

    def test_a_drifted_role_is_reset(self):
        state = _converged()
        state["user.cfg"]["roles"]["InfinitoTemplateClone"]["VM.Config.Disk"] = 1
        run = self._apply(state)
        self.assertEqual(
            run.calls,
            [
                {
                    "method": "PVE::API2::Role->update_role",
                    "param": {"roleid": "InfinitoTemplateClone", "privs": "VM.Clone"},
                }
            ],
        )

    def test_destroy_refuses_while_the_pool_holds_a_vm(self):
        run = run_script(SCRIPT, _converged({"101": 1}), _env("destroy"))
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("101", run.stderr)
        self.assertEqual(run.calls, [])

    def test_destroy_removes_acls_token_user_and_pool(self):
        run = run_script(SCRIPT, _converged(), _env("destroy"))
        self.assertEqual(run.returncode, 0, run.stderr)
        methods = _methods(run)
        self.assertEqual(
            methods[-3:],
            ["User->remove_token", "User->delete_user", "Pool->delete_pool"],
        )
        revokes = [
            call["param"] for call in run.calls if call["method"].endswith("update_acl")
        ]
        self.assertTrue(all(param["delete"] == 1 for param in revokes))
        self.assertEqual(
            len(revokes),
            2 * len(proxmox_workspace_acls(WORKSPACE, PROXMOX["workspaces"])),
        )

    def test_destroy_of_a_gone_workspace_changes_nothing(self):
        run = run_script(SCRIPT, _empty(), _env("destroy"))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.calls, [])

    def test_a_malformed_call_is_refused(self):
        for env in (
            {**_env(), "PROXMOX_WORKSPACE_ID": "ws-1"},
            {**_env(), "PROXMOX_WORKSPACE_ACTION": "rename"},
        ):
            run = run_script(SCRIPT, _empty(), env)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("[FAIL]", run.stderr)
            self.assertEqual(run.calls, [])
