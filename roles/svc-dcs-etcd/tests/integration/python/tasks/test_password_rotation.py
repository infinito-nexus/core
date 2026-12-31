"""Which passwords the users of the coordination store hold after a deploy."""

import secrets
import tempfile
import unittest
from pathlib import Path

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "svc-dcs-etcd"
STORE = ROLE / "tests/integration/python/tasks/fixtures/etcd_users_stub.sh"


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestPasswordRotation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.users = self.base / "users"
        self.users.mkdir()

    def _deploy(self, held, declared):
        """Returns: the password each user holds after the deploy.

        Args:
            held: the password of each user before it, root among them once logins are required.
            declared: the password the inventory declares for each user.
        """
        for user, password in held.items():
            (self.users / user).write_text(password, encoding="utf-8")
        if held:
            (self.base / "auth-on").touch()
        declared_vars = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
        run = play_with_fake_container(
            self.base,
            STORE,
            load_yaml_any(str(ROLE / "tasks" / "03_auth.yml")),
            {
                "ETCD_AUTH_FAILED_ERROR": declared_vars["ETCD_AUTH_FAILED_ERROR"],
                "ETCD_AUTH_REQUIRED_ERROR": declared_vars["ETCD_AUTH_REQUIRED_ERROR"],
                "ETCD_CONSUMERS": [
                    {"user": user, "password": password, "prefix": f"/{user}/"}
                    for user, password in declared.items()
                    if user != "root"
                ],
                "ETCD_DELAY": 0,
                "ETCD_EXEC_ADDRESS": "etcd",
                "ETCD_EXEC_HOST": "localhost",
                "ETCD_RETRIES": 1,
                "ETCD_ROOT_PASSWORD": declared["root"],
                "ETCDCTL": "etcdctl",
                "MASK_CREDENTIALS_IN_LOGS": True,
                "etcd_cluster_root_password": (held or declared)["root"],
            },
        )
        self.assertEqual(0, run["rc"], run["output"])
        return {path.name: read_text(str(path)) for path in self.users.iterdir()}

    def test_a_rotation_reaches_every_user_and_adds_the_missing_one(self):
        held = {user: secrets.token_hex(8) for user in ("root", "known")}
        declared = {user: secrets.token_hex(8) for user in ("root", "known", "added")}
        self.assertEqual(declared, self._deploy(held, declared))

    def test_the_first_deploy_creates_the_users_and_requires_logins(self):
        declared = {user: secrets.token_hex(8) for user in ("root", "added")}
        self.assertEqual(declared, self._deploy({}, declared))
        self.assertTrue((self.base / "auth-on").exists())


if __name__ == "__main__":
    unittest.main()
