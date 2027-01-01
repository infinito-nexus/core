from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT
from ._shell_environ import without_login
from .test_kv_handoff import FIXTURES, VVV_WITH_MODULE_ARGS, _inventory, _playbook

STEP = PROJECT_ROOT / "roles" / "web-app-openbao" / "tasks" / "02_auth.yml"
FORGOTTEN = {
    "name": "Check that the play holds the root token no more",
    "ansible.builtin.assert": {"that": "openbao_root_token == ''", "quiet": True},
}
ROOT_LOGIN = "bootstrap-root-1f7a"
SHORT_LOGIN = "root-of-15-minutes-9c3e"
SECRET_ID = "secret-id-77c2"
CREATED = "token create -orphan -policy=root -ttl=15m -renewable=false -field=token"
REVOKED = "token revoke -self"
PINNED = "write auth/approle/role/ansible/custom-secret-id secret_id=-"
VARIABLES = {
    "OPENBAO_ANSIBLE_APPROLE": "ansible",
    "OPENBAO_APPROLE_ROLE_ID": "role-id",
    "OPENBAO_APPROLE_SECRET_ID": SECRET_ID,
    "OPENBAO_HOST_NODE": "bao",
    "OPENBAO_LOCAL_CID": "openbao",
    "OPENBAO_POLICY_DIR_DOCKER": "/policies",
    "openbao_root_token": ROOT_LOGIN,
}


@unittest.skipUnless(_playbook(), "ansible-playbook is required")
class TestTheRootLoginEndsWithItsStep(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workdir = Path(tmp.name)
        self.bin = self.workdir / "bin"
        self.bin.mkdir()
        (self.bin / "container").symlink_to(FIXTURES / "container_exec.sh")
        (self.bin / "bao").symlink_to(FIXTURES / "bao" / "root_login.sh")

    def _environment(self, refuses: str) -> dict[str, str]:
        return {
            **without_login(),
            **VVV_WITH_MODULE_ARGS,
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_LOCAL_TEMP": str(self.workdir / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(self.workdir / "ansible-remote"),
            "ANSIBLE_NOCOLOR": "1",
            "PYTHONPATH": str(PROJECT_ROOT),
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.workdir),
            "FAKE_BAO_CALLS": str(self.workdir / "calls"),
            "FAKE_BAO_USED": str(self.workdir / "used"),
            "FAKE_BAO_REVOKED": str(self.workdir / "revoked"),
            "FAKE_BAO_SHORT_LOGIN": SHORT_LOGIN,
            "FAKE_BAO_REFUSES": refuses,
        }

    def _run(self, *, refuses: str = "", masked: bool = True) -> tuple[bool, str]:
        """
        Args:
            refuses: the first two words of the ``bao`` command that fails.
            masked: the deployment's MASK_CREDENTIALS_IN_LOGS.

        Returns:
            Whether the play succeeded, and what it printed at ``-vvv``.
        """
        inventory, play = self.workdir / "inventory.yml", self.workdir / "play.yml"
        dump_yaml(inventory, _inventory({"openbao": ["bao"]}))
        dump_yaml(
            play,
            [
                {
                    "hosts": "bao",
                    "gather_facts": False,
                    "vars": {**VARIABLES, "MASK_CREDENTIALS_IN_LOGS": masked},
                    "tasks": [{"ansible.builtin.include_tasks": str(STEP)}, FORGOTTEN],
                }
            ],
        )
        result = subprocess.run(
            [_playbook(), "-i", str(inventory), str(play)],
            cwd=str(PROJECT_ROOT),
            env=self._environment(refuses),
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
        return result.returncode == 0, result.stdout + result.stderr

    def _lines(self, name: str) -> list[str]:
        written = self.workdir / name
        return read_text(str(written)).splitlines() if written.exists() else []

    def _assert_only_the_short_login_was_used_and_ended(self, printed: str) -> None:
        self.assertEqual(
            self._lines("calls")[:2],
            [CREATED, REVOKED],
            "a root login without its 15 minutes stays valid when the play dies",
        )
        self.assertEqual(set(self._lines("used")), {SHORT_LOGIN})
        self.assertEqual(self._lines("revoked"), [ROOT_LOGIN, SHORT_LOGIN])
        self.assertFalse((self.workdir / ".vault-token").exists())
        for secret in (ROOT_LOGIN, SHORT_LOGIN, SECRET_ID):
            self.assertNotIn(secret, printed)
            self.assertNotIn(secret, " ".join(self._lines("calls")))

    def test_the_step_pins_the_approle_and_ends_both_logins(self) -> None:
        succeeded, printed = self._run()

        self.assertTrue(succeeded, printed)
        self.assertEqual(self._lines("calls").count(PINNED), 1)
        self._assert_only_the_short_login_was_used_and_ended(printed)

    def test_a_login_of_the_developers_shell_stays_out(self) -> None:
        with unittest.mock.patch.dict(
            os.environ, {"BAO_TOKEN": "developer-login-4d2b"}
        ):
            succeeded, printed = self._run()

        self.assertTrue(succeeded, printed)
        self._assert_only_the_short_login_was_used_and_ended(printed)

    def test_a_step_that_fails_in_between_ends_the_login_too(self) -> None:
        succeeded, printed = self._run(refuses="policy write")

        self.assertFalse(succeeded)
        self.assertIn("bao refuses policy write", printed)
        self.assertNotIn(PINNED, self._lines("calls"))
        self._assert_only_the_short_login_was_used_and_ended(printed)

    def test_nothing_is_changed_while_the_root_token_cannot_be_swapped(self) -> None:
        for refused in ("token create", "token revoke"):
            with self.subTest(refused=refused):
                self.setUp()
                succeeded, _ = self._run(refuses=refused)

                self.assertFalse(succeeded)
                self.assertGreater(self._lines("calls").count(CREATED), 1)
                self.assertEqual(self._lines("used"), [])

    def test_negative_control_an_unmasked_vvv_log_shows_the_token(self) -> None:
        _, printed = self._run(masked=False)

        self.assertIn(ROOT_LOGIN, printed)


if __name__ == "__main__":
    unittest.main()
