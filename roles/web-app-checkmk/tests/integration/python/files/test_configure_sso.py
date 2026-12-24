import os
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-checkmk/files/shell/configure-sso.sh"
RECORD_STUB = Path(__file__).parent / "fixtures" / "record.sh"
SITES = "/omd/sites/"
RELOAD = "su - cmk -c omd reload apache"
RESTART = "su - cmk -c omd restart apache"


class TestConfigureSso(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        for name in ("chown", "su"):
            (bin_dir / name).symlink_to(RECORD_STUB)
        self.log = root / "calls.log"
        self.log.touch()
        site = root / "sites" / "cmk"
        self.config = site / "etc/check_mk/multisite.d"
        self.sync_time = site / "var/check_mk/web/ldap_ldap_infinito_sync_time.mk"
        self.sync_time.parent.mkdir(parents=True)
        self.sync_time.write_text("1766500000.0\n", encoding="utf-8")
        script = read_text(str(SCRIPT))
        self.assertIn(SITES, script)
        self.script = script.replace(SITES, f"{root}/sites/")
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(self.log),
            "STUB_FAIL_ON": "",
            "LDAP_SERVER": "ldap.example.test",
            "LDAP_PORT": "389",
            "LDAP_BIND_DN": "cn=administrator,dc=example,dc=test",
            "LDAP_BIND_PASSWORD": "bind-value-0",
            "LDAP_USER_DN": "ou=users,dc=example,dc=test",
            "LDAP_UID_ATTR": "uid",
            "LDAP_USER_FILTER": "(objectClass=inetOrgPerson)",
            "LDAP_GROUP_DN": "ou=roles,dc=example,dc=test",
            "LDAP_GROUP_FILTER": "(objectClass=groupOfNames)",
            "LDAP_GROUP_MEMBER_ATTR": "member",
            "LDAP_PAGER_ATTR": "mobile",
            "LDAP_ROLE_ADMIN_DN": "cn=admin,ou=roles,dc=example,dc=test",
            "LDAP_ROLE_USER_DN": "cn=user,ou=roles,dc=example,dc=test",
            "LDAP_ROLE_GUEST_DN": "cn=guest,ou=roles,dc=example,dc=test",
        }

    def configure(self, *, sso, ldap, **env):
        return subprocess.run(
            ["bash", "-s"],
            input=self.script,
            env={
                **self.env,
                "CHECKMK_SSO_ENABLED": str(sso).lower(),
                "CHECKMK_LDAP_ENABLED": str(ldap).lower(),
                **env,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def calls(self):
        text = self.log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        return text.splitlines()

    def test_ldap_alone_adds_no_trust_in_an_identity_header(self):
        done = self.configure(ldap=True, sso=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        written = self.config.rglob("*.mk")  # nocheck: project-walk tempdir
        self.assertEqual([path.name for path in written], ["user_connections.mk"])

    def test_the_bind_password_reaches_the_connector_unexpanded(self):
        password = "it's $HOME `id` $(id) & 100%"
        done = self.configure(ldap=True, LDAP_BIND_PASSWORD=password, sso=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        written = runpy.run_path(str(self.config / "wato/user_connections.mk"))
        self.assertEqual(
            written["user_connections"][0]["bind"],
            (self.env["LDAP_BIND_DN"], ("password", password)),
        )

    def test_a_connector_python_cannot_read_stops_before_the_site_reloads(self):
        self.assertNotEqual(
            self.configure(ldap=True, LDAP_PORT="", sso=False).returncode, 0
        )
        self.assertEqual(self.calls(), [])

    def test_a_new_connector_forgets_when_the_last_sync_ran(self):
        done = self.configure(ldap=True, sso=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(self.sync_time.exists())

    def test_the_site_user_owns_the_configuration_before_apache_reads_it(self):
        done = self.configure(sso=True, ldap=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls(), [f"chown -R cmk:cmk {self.config}", RELOAD])

    def test_an_apache_that_cannot_reload_is_restarted(self):
        done = self.configure(sso=True, STUB_FAIL_ON="omd reload", ldap=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls()[1:], [RELOAD, RESTART])

    def test_an_apache_that_neither_reloads_nor_restarts_fails_the_deploy(self):
        done = self.configure(sso=True, STUB_FAIL_ON="apache", ldap=False)
        self.assertNotEqual(done.returncode, 0)


if __name__ == "__main__":
    unittest.main()
