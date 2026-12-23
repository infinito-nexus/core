from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.templating.ansible import _trust_as_template

_unit = importlib.import_module(
    "roles.web-app-joomla.tests.unit.python.test_ldap_settings"
)
LDAP = _unit.LDAP
ROLE = _unit.ROLE
_task = _unit._task
_templated = _unit._templated

CONTAINER_STUB = Path(__file__).parent / "fixtures" / "container.sh"


@unittest.skipIf(shutil.which("bash") is None, "bash is not installed")
class TestBindCredentialHandOver(unittest.TestCase):
    def _run(self, fragment: str, ldap_login: bool) -> subprocess.CompletedProcess:
        task = _task(fragment)
        variables = {
            "JOOMLA_WEB_USER": "www-data",
            "JOOMLA_DOCROOT": "/var/www/html",
            "JOOMLA_LDAP_ENABLED": ldap_login,
            "JOOMLA_LDAP_PARAMS": {},
            "JOOMLA_LOCAL_CID": "joomla",
            "LDAP": LDAP,
            "role_path": str(ROLE),
        }
        command = _templated(
            _trust_as_template(task["ansible.builtin.shell"]), variables, {}
        )
        stdin = _templated(_trust_as_template(task["args"]["stdin"]), variables, {})
        with tempfile.TemporaryDirectory() as bin_dir:
            (Path(bin_dir) / "container").symlink_to(CONTAINER_STUB)
            return subprocess.run(
                ["bash", "-c", command],
                input=stdin + "\n",
                env={"PATH": f"{bin_dir}:{os.environ['PATH']}"},
                capture_output=True,
                text=True,
                check=False,
            )

    def test_the_plugin_gets_the_credential_only_while_the_ldap_login_is_on(self):
        for fragment in ("Read the stored", "Converge the core LDAP"):
            for ldap_login, handed in (
                (False, "<>"),
                (True, f"<{LDAP['BIND_CREDENTIAL']}>"),
            ):
                with self.subTest(task=fragment, ldap_login=ldap_login):
                    result = self._run(fragment, ldap_login=ldap_login)
                    self.assertEqual(0, result.returncode, result.stderr)
                    self.assertEqual(handed, result.stdout)


if __name__ == "__main__":
    unittest.main()
