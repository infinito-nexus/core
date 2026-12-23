# covers: roles/web-app-semaphore/** roles/web-app-semaphore/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cli.administration.inventory.provision.reset import reset_credentials
from cli.administration.inventory.ruamel_io import load_document

from . import PROJECT_ROOT

MODULE = "cli.administration.inventory.provision.reset"
APPLICATION = "web-app-semaphore"
AT_REST = "access_key_encryption"
SESSION = "cookie_encryption"

HOST_VARS = f"""\
---
applications:
  {APPLICATION}:
    secrets:
      credentials:
        {AT_REST}: !vault |
          $ANSIBLE_VAULT;1.1;AES256
          6174726573740a
        {SESSION}: !vault |
          $ANSIBLE_VAULT;1.1;AES256
          73657373696f6e0a
"""


class TestRotationKeepsTheAtRestKey(unittest.TestCase):
    def setUp(self):
        self.workdir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.workdir, ignore_errors=True)
        self.host_vars_file = self.workdir / "host_vars" / "localhost.yml"
        self.host_vars_file.parent.mkdir(parents=True)
        self.host_vars_file.write_text(HOST_VARS, encoding="utf-8")
        with patch(f"{MODULE}.generate_credentials_for_roles"):
            reset_credentials(
                application_ids=[APPLICATION],
                roles_dir=PROJECT_ROOT / "roles",
                host_vars_file=self.host_vars_file,
                vault_password_file=self.workdir / ".password",
                project_root=PROJECT_ROOT,
                env=None,
                schema=True,
                users=False,
                exclude=set(),
            )
        self.credentials = load_document(self.host_vars_file)["applications"][
            APPLICATION
        ]["secrets"]["credentials"]

    def test_the_at_rest_key_survives_the_rotation(self):
        self.assertIn(AT_REST, self.credentials)

    def test_a_session_key_of_the_same_role_still_rotates(self):
        self.assertNotIn(SESSION, self.credentials)


if __name__ == "__main__":
    unittest.main()
