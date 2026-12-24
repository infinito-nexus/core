import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-keycloak/files/shell/sync_realm_design.sh"
STUBS = Path(__file__).parent / "fixtures"
THEME = "corporate"
TITLE = 'Müller & "Söhne" $HOME'
MARKED = '<div class="kc-logo-text"><span>{}</span></div>'
THEMED = dict.fromkeys(("loginTheme", "accountTheme", "adminTheme"), THEME)


class TestSyncRealmDesign(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.update = self.dir / "update"
        self.env = {
            **os.environ,
            "STUB_LOG": str(self.dir),
            "STUB_USER_ID": "unused",
            "KEYCLOAK_EXEC_CONTAINER": f"{STUBS / 'container.sh'} exec -i keycloak",
            "KEYCLOAK_KCADM": str(STUBS / "kcadm.sh"),
            "KEYCLOAK_REALM": "corp",
            "KEYCLOAK_THEME": THEME,
            "KEYCLOAK_THEME_ENABLED": "true",
            "KEYCLOAK_DISPLAY_NAME_MANAGED": "true",
            "KEYCLOAK_DISPLAY_NAME": TITLE,
            "KEYCLOAK_DISPLAY_NAME_HTML": MARKED.format(TITLE),
        }

    def run_script(self, **env):
        return subprocess.run(
            ["bash", str(SCRIPT)],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def sync(self, realm, **env):
        """Args: realm: settings of the realm. Returns: the settings after the run."""
        answer = f"Session refreshed\n{json.dumps(realm, indent=2)}\n"
        (self.dir / "realm").write_text(answer.replace("\n", "\r\n"), encoding="utf-8")
        self.update.unlink(missing_ok=True)
        done = self.run_script(**env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual("updated" in done.stdout, self.update.exists())
        if not self.update.exists():
            return realm
        sent = self.update.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        pairs = [line.split("=", 1) for line in sent.splitlines() if "=" in line]
        return {**realm, **{key: value.strip('"') for key, value in pairs}}

    def test_an_untouched_realm_gets_the_design_once(self):
        realm = self.sync({"loginTheme": ""})
        self.assertEqual(
            realm,
            {**THEMED, "displayName": TITLE, "displayNameHtml": MARKED.format(TITLE)},
        )
        self.sync(realm)
        self.assertFalse(self.update.exists())

    def test_what_an_administrator_chose_stays(self):
        chosen = {
            **THEMED,
            "loginTheme": "their-theme",
            "displayName": "Their name",
            "displayNameHtml": "<b>Their name</b>",
        }
        self.assertEqual(self.sync(chosen), chosen)
        released = self.sync(chosen, KEYCLOAK_THEME_ENABLED="false")
        self.assertEqual(released, {**chosen, "accountTheme": "", "adminTheme": ""})

    def test_a_new_corporate_title_replaces_the_former_one(self):
        former = {
            **THEMED,
            "displayName": "Former",
            "displayNameHtml": MARKED.format("Former"),
        }
        realm = self.sync(former)
        self.assertEqual(realm["displayName"], TITLE)
        self.assertEqual(realm["displayNameHtml"], MARKED.format(TITLE))

    def test_switching_the_design_off_takes_the_corporate_title_back(self):
        realm = {
            **THEMED,
            "displayName": TITLE,
            "displayNameHtml": MARKED.format(TITLE),
        }
        self.assertEqual(
            self.sync(realm, KEYCLOAK_THEME_ENABLED="false"), dict.fromkeys(realm, "")
        )

    def test_a_realm_without_managed_title_only_changes_its_themes(self):
        self.assertEqual(self.sync({}, KEYCLOAK_DISPLAY_NAME_MANAGED="false"), THEMED)

    def test_a_realm_that_cannot_be_read_is_not_written(self):
        self.assertNotEqual(self.run_script().returncode, 0)
        self.assertFalse(self.update.exists())


if __name__ == "__main__":
    unittest.main()
