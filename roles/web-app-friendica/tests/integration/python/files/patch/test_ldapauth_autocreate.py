import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT / "roles/web-app-friendica/files/shell/patch/ldapauth_autocreate.sh"
)
ADDON = """<?php
function ldap_createaccount($username, $password, $email)
{
\ttry {
\t\t$user = User::create(['username' => $username]);
\t\treturn $user;
\t} catch (Exception $e) {
\t\treturn null;
\t}
}

function ldap_other($user)
{
\tif ($user) {
\t\treturn $user;
\t}
}
"""


class TestLdapauthAutocreate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addon = Path(tmp.name) / "ldapauth.php"

    def patch(self):
        return subprocess.run(
            ["bash", str(SCRIPT), "env LC_ALL=C.UTF-8", str(self.addon)],
            capture_output=True,
            text=True,
            check=False,
        )

    def content(self):
        return self.addon.read_text(encoding="utf-8")  # nocheck: cache-read tempdir

    def test_only_the_account_creation_unwraps_the_user_and_only_once(self):
        self.addon.write_text(ADDON, encoding="utf-8")
        self.assertEqual(self.patch().stdout, "PATCHED\n")
        creation, other = self.content().split("function ldap_other")
        self.assertIn("return $user['user'] ?? $user;", creation)
        self.assertEqual(other, ADDON.split("function ldap_other")[1])
        patched = self.content()
        self.assertEqual(self.patch().stdout, "ALREADY\n")
        self.assertEqual(self.content(), patched)

    def test_an_addon_upstream_rewrote_fails_the_deploy_and_stays_as_it_is(self):
        rewritten = ADDON.replace("return $user;", "return $account;")
        self.addon.write_text(rewritten, encoding="utf-8")
        self.assertNotEqual(self.patch().returncode, 0)
        self.assertEqual(self.content(), rewritten)


if __name__ == "__main__":
    unittest.main()
