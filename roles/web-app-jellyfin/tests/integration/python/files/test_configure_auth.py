import hashlib
import itertools
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import NamedTuple

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-jellyfin/files/shell/configure-auth.sh"

AUTH_RESPONSE = (
    '{"User":{"Name":"administrator","ServerId":"e5c","Id":"a1b2c3d4",'
    '"HasPassword":true,"Configuration":{"PlayDefaultAudioTrack":true},'
    '"Policy":{"IsAdministrator":true}},"SessionInfo":{"Id":"s1"},'
    '"AccessToken":"tok-abc-123","ServerId":"e5c"}'
)

_SED = re.compile(r"sed -n '(s/\.\*\"(?:AccessToken|User)\".*?/p)'")

API = "http://jellyfin.test"
TOKEN = "tok-abc-123"
PIN = "pin-7788"
PIN_TOKEN = "pin-tok-456"
PIN_AUTH_RESPONSE = AUTH_RESPONSE.replace(TOKEN, PIN_TOKEN)
FORMER_ADMIN = "former-admin"
NEW_ACCOUNT = (
    '{"Name":"administrator","ServerId":"e5c","Id":"n3w1d","HasPassword":true,'
    '"Configuration":{"OrderedViews":[]},"Policy":{"IsAdministrator":false,'
    '"IsHidden":true,"BlockedTags":[],"AuthenticationProviderId":"default"}}'
)
TOKEN_HEADER = f'Authorization: MediaBrowser Token="{TOKEN}"'
PIN_TOKEN_HEADER = f'Authorization: MediaBrowser Token="{PIN_TOKEN}"'
SSO_CONFIGURATION = f"{API}/Plugins/505ce9d1-d916-42fa-86ca-673ef241d7df/Configuration"
BRANDING = f"{API}/System/Configuration/branding"
ADMIN_CHECK = (f"{API}/Auth/Keys", TOKEN_HEADER)
CONFIGURE_CALLS = [
    ADMIN_CHECK,
    (SSO_CONFIGURATION, TOKEN_HEADER),
    (BRANDING, TOKEN_HEADER),
]


class _Scenario(NamedTuple):
    phase: str
    server_state: tuple[str, ...]
    writes: list[str]
    calls: list[tuple[str, str]]
    sso: bool = True
    directory: bool = False
    refused_url: str = ""


INSTALL_CALLS = [
    ADMIN_CHECK,
    (f"{API}/Repositories", TOKEN_HEADER),
    (f"{API}/Packages/Installed/SSO%20Authentication", TOKEN_HEADER),
]
SET_UP = ("wizard-closed", "password-accepted")

SCENARIOS = {
    "install": _Scenario("install", SET_UP, [TOKEN_HEADER], INSTALL_CALLS),
    "first-start-refuses-the-user": _Scenario(
        "install", ("starting",), [TOKEN_HEADER], INSTALL_CALLS
    ),
    "wizard-step-fails-once": _Scenario(
        "install", ("remote-access-fails-once",), [TOKEN_HEADER], INSTALL_CALLS
    ),
    "configure": _Scenario("configure", SET_UP, [TOKEN_HEADER], CONFIGURE_CALLS),
    "password-reset": _Scenario(
        "configure",
        ("wizard-closed",),
        [PIN_TOKEN_HEADER, TOKEN_HEADER],
        [
            (f"{API}/Users/a1b2c3d4/Password", PIN_TOKEN_HEADER),
            (f"{API}/Sessions/Logout", PIN_TOKEN_HEADER),
            *CONFIGURE_CALLS,
        ],
    ),
    "admin-of-an-older-release": _Scenario(
        "install",
        ("wizard-closed", "admin-unknown"),
        [PIN_TOKEN_HEADER, TOKEN_HEADER],
        [
            (f"{API}/Users/a1b2c3d4/Password", PIN_TOKEN_HEADER),
            (f"{API}/Users/New", PIN_TOKEN_HEADER),
            (f"{API}/Users/n3w1d/Policy", PIN_TOKEN_HEADER),
            (f"{API}/Sessions/Logout", PIN_TOKEN_HEADER),
            *INSTALL_CALLS,
        ],
    ),
}

FIXTURES = Path(__file__).parent / "fixtures"
STUBS = ("container", "curl", "sleep")

BIND_PASSWORD = "bind<&>secret"
CLIENT_SECRET = 'oidc"\\secret'
OIDC = {
    "JELLYFIN_OIDC_ISSUER": 'http://auth.test/realms/ma"in',
    "JELLYFIN_OIDC_CLIENT_ID": 'jelly"\\fin',
    "JELLYFIN_OIDC_ADMIN_ROLE": 'jellyfin"\\administrator',
    "JELLYFIN_OIDC_ROLE_CLAIM": 'ro"\\les',
    "JELLYFIN_OIDC_USERNAME_CLAIM": 'preferred"\\username',
}
MANIFEST = 'http://plugins.test/mani"fest.json'
SEARCH_FILTER = "(&(objectclass=inetOrgPerson)(memberOf=cn=apps,dc=test))"
PLUGIN_FILE = "LDAP-Auth.dll"
PLUGIN_VERSION = "23.0.0.0"


class _Mode(NamedTuple):
    sso: bool
    directory: bool


NATIVE_APPS_OFF = _Mode(sso=True, directory=False)
NATIVE_APPS_ON = _Mode(sso=True, directory=True)
DIRECTORY_ONLY = _Mode(sso=False, directory=True)


class _Run(NamedTuple):
    returncode: int
    output: str
    container_tmp: Path
    argvs: list[list[str]]
    stdins: list[list[str]]
    headers: list[list[str]]

    @property
    def header_files(self) -> set[str]:
        return {path for _, path, _ in self.headers}

    def posted(self, url: str) -> list:
        return [json.loads(body) for *command, body in self.stdins if url in command]


def _records(path: Path) -> list[list[str]]:
    if not path.exists():
        return []
    return [
        record.split("\x1f") for record in read_text(str(path)).split("\x1e") if record
    ]


def _directory_env(root: Path) -> dict[str, str]:
    plugin = root / "plugin.zip"
    with zipfile.ZipFile(plugin, "w") as archive:
        archive.writestr(PLUGIN_FILE, "current")
    packed = plugin.read_bytes()  # nocheck: cache-read tempdir
    digest = hashlib.md5(packed, usedforsecurity=False).hexdigest()
    return {
        "STUB_PLUGIN": str(plugin),
        "JELLYFIN_LDAP_PLUGIN_URL": "http://plugins.test/ldap-plugin.zip",
        "JELLYFIN_LDAP_PLUGIN_VERSION": PLUGIN_VERSION,
        "JELLYFIN_LDAP_PLUGIN_MD5": digest,
        "JELLYFIN_LDAP_SERVER": "ldap.test",
        "JELLYFIN_LDAP_PORT": "389",
        "JELLYFIN_LDAP_BIND_DN": "cn=reader,dc=test",
        "JELLYFIN_LDAP_BASE_DN": "ou=users,dc=test",
        "JELLYFIN_LDAP_SEARCH_FILTER": SEARCH_FILTER,
        "JELLYFIN_LDAP_SEARCH_ATTRIBUTES": "uid",
        "JELLYFIN_LDAP_ADMIN_FILTER": "(memberOf=cn=admins,dc=test)",
        "JELLYFIN_LDAP_UID_ATTR": "uid",
        "JELLYFIN_LDAP_PASSWORD_ATTR": "userPassword",
        "JELLYFIN_LDAP_PHOTO_ATTR": "jpegPhoto",
    }


def _run(
    root: Path,
    scenario: _Scenario,
    config: Path | None = None,
    new_account: str = NEW_ACCOUNT,
) -> _Run:
    config = config or root / "config"
    stubs, log, tmp, container_tmp = (
        root / name for name in ("bin", "log", "tmp", "container-tmp")
    )
    for directory in (stubs, log, tmp, container_tmp, config):
        directory.mkdir(parents=True, exist_ok=True)
    for name in STUBS:
        (stubs / name).symlink_to(FIXTURES / f"{name}.sh")
    for state in scenario.server_state:
        (log / state).touch()
    done = subprocess.run(
        ["bash", str(SCRIPT)],
        input="\n".join(
            (
                "admin-secret",
                BIND_PASSWORD if scenario.directory else "",
                CLIENT_SECRET if scenario.sso else "",
                "",
            )
        ),
        capture_output=True,
        text=True,
        env={
            "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
            "TMPDIR": str(tmp),
            "STUB_LOG": str(log),
            "STUB_CONFIG": str(config),
            "STUB_CONTAINER_TMP": str(container_tmp),
            "STUB_REFUSED_URL": scenario.refused_url,
            "STUB_PIN": PIN,
            "STUB_AUTH_RESPONSE": AUTH_RESPONSE,
            "STUB_PIN_AUTH_RESPONSE": PIN_AUTH_RESPONSE,
            "STUB_NEW_ACCOUNT": new_account,
            "JELLYFIN_API": API,
            "JELLYFIN_CT": "jellyfin",
            "JELLYFIN_PHASE": scenario.phase,
            "JELLYFIN_ADMIN_USERNAME": "administrator",
            "JELLYFIN_FORMER_ADMIN_USERNAME": FORMER_ADMIN,
            "JELLYFIN_SSO_ENABLED": str(scenario.sso).lower(),
            "JELLYFIN_LDAP_PLUGIN_ENABLED": str(scenario.directory).lower(),
            "JELLYFIN_LOGIN_SSO_ENABLED": str(scenario.sso).lower(),
            "JELLYFIN_LOGIN_FORM_ENABLED": "true",
            "JELLYFIN_SSO_PLUGIN_MANIFEST": MANIFEST,
            **OIDC,
            "JELLYFIN_OIDC_DISABLE_HTTPS": "true",
            **(_directory_env(root) if scenario.directory else {}),
        },
        timeout=60,
        check=False,
    )
    return _Run(
        done.returncode,
        done.stdout + done.stderr,
        container_tmp,
        _records(log / "argv"),
        _records(log / "stdin"),
        _records(log / "headers"),
    )


def _apply(expression: str, payload: str) -> str:
    done = subprocess.run(
        ["sed", "-n", expression],
        input=payload,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


class TestConfigureAuthExtraction(unittest.TestCase):
    def setUp(self) -> None:
        self.source = read_text(str(SCRIPT))
        self.expressions = _SED.findall(self.source)

    def test_one_response_yields_both_the_token_and_the_user_id(self):
        self.assertEqual(len(self.expressions), 2)
        extracted = {
            _apply(expression, AUTH_RESPONSE) for expression in self.expressions
        }
        self.assertEqual(extracted, {"tok-abc-123", "a1b2c3d4"})

    def test_a_response_without_a_token_extracts_nothing(self):
        for expression in self.expressions:
            with self.subTest(expression=expression):
                self.assertEqual(_apply(expression, '{"Error":"Unauthorized"}'), "")


def _requested(run: _Run, path: str) -> int:
    return sum(f"{API}{path}" in argv for argv in run.argvs if argv[0] == "curl")


class TestConfigureAuthClosesTheWizard(unittest.TestCase):
    def _run_scenario(self, scenario: _Scenario) -> _Run:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return _run(Path(tmp.name), scenario)

    def test_a_failed_later_step_is_retried_until_the_wizard_is_completed(self):
        run = self._run_scenario(SCENARIOS["wizard-step-fails-once"])
        self.assertEqual(run.returncode, 0, run.output)
        self.assertEqual(_requested(run, "/Startup/RemoteAccess"), 2)
        self.assertEqual(_requested(run, "/Startup/Complete"), 1)

    def test_a_completed_wizard_is_left_after_one_refused_request(self):
        run = self._run_scenario(SCENARIOS["configure"])
        self.assertEqual(run.returncode, 0, run.output)
        self.assertEqual(_requested(run, "/Startup/Configuration"), 1)
        self.assertEqual(_requested(run, "/Startup/User"), 0)
        self.assertEqual(_requested(run, "/Users/AuthenticateByName"), 1)

    def test_a_wizard_that_never_completes_fails_without_a_password_reset(self):
        run = self._run_scenario(
            _Scenario("install", ("remote-access-broken",), [], [])
        )
        self.assertNotEqual(run.returncode, 0, run.output)
        self.assertEqual(_requested(run, "/Users/ForgotPassword"), 0)
        self.assertEqual(run.headers, [])


class TestConfigureAuthAdoptsTheFormerAdmin(unittest.TestCase):
    def _run_state(
        self, *state: str, refused_url: str = "", new_account: str = NEW_ACCOUNT
    ) -> _Run:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return _run(
            Path(tmp.name),
            _Scenario("install", state, [], [], refused_url=refused_url),
            new_account=new_account,
        )

    def test_the_declared_account_becomes_an_administrator(self) -> None:
        run = self._run_state("wizard-closed", "admin-unknown")
        self.assertEqual(run.returncode, 0, run.output)
        self.assertEqual(
            run.posted(f"{API}/Users/New"),
            [{"Name": "administrator", "Password": "admin-secret"}],
        )
        self.assertEqual(
            run.posted(f"{API}/Users/n3w1d/Policy"),
            [json.loads(NEW_ACCOUNT)["Policy"] | {"IsAdministrator": True}],
        )

    def test_the_former_account_loses_its_known_password(self) -> None:
        run = self._run_state("wizard-closed", "admin-unknown")
        (change,) = run.posted(f"{API}/Users/a1b2c3d4/Password")
        self.assertEqual(change["CurrentPw"], PIN)
        self.assertRegex(change["NewPw"], "^[0-9a-f]{64}$")

    def test_without_a_random_password_the_former_account_is_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            od = Path(tmp) / "bin" / "od"
            od.parent.mkdir()
            od.symlink_to(shutil.which("false"))
            run = _run(
                Path(tmp),
                _Scenario("install", ("wizard-closed", "admin-unknown"), [], []),
            )
        self.assertEqual(run.returncode, 1, run.output)
        self.assertEqual(_requested(run, "/Users/ForgotPassword"), 1)

    def test_a_known_administrator_never_touches_the_former_account(self) -> None:
        run = self._run_state("wizard-closed")
        self.assertEqual(run.returncode, 0, run.output)
        self.assertEqual(run.posted(f"{API}/Users/New"), [])
        self.assertEqual(_requested(run, "/Users/ForgotPassword"), 1)

    def test_an_account_without_the_right_is_deleted_again(self) -> None:
        for refused, deleted in (("n3w1d/Policy", 1), ("New", 0)):
            with self.subTest(refused=refused):
                run = self._run_state(
                    "wizard-closed",
                    "admin-unknown",
                    refused_url=f"{API}/Users/{refused}",
                )
                deletes = [
                    argv
                    for argv in run.argvs
                    if argv[0] == "curl"
                    and "DELETE" in argv
                    and f"{API}/Users/n3w1d" in argv
                ]
                self.assertEqual(len(deletes), deleted)

    def test_an_answer_without_a_policy_leaves_no_account_behind(self) -> None:
        run = self._run_state(
            "wizard-closed", "admin-unknown", new_account='{"Id":"n3w1d"}'
        )
        self.assertEqual(run.returncode, 1, run.output)
        self.assertEqual(run.posted(f"{API}/Users/n3w1d/Policy"), [])
        self.assertTrue(
            any("DELETE" in argv and f"{API}/Users/n3w1d" in argv for argv in run.argvs)
        )

    def test_a_declared_account_without_the_right_stops_the_deploy(self) -> None:
        for state in ((), ("wizard-closed", "admin-unknown")):
            with self.subTest(state=state):
                run = self._run_state(
                    *(state or SET_UP), refused_url=f"{API}/Auth/Keys"
                )
                self.assertEqual(run.returncode, 1, run.output)
                self.assertIn("is no administrator", run.output)

    def test_a_refused_step_stops_the_deploy(self) -> None:
        for path in ("a1b2c3d4/Password", "New", "n3w1d/Policy"):
            with self.subTest(path=path):
                run = self._run_state(
                    "wizard-closed", "admin-unknown", refused_url=f"{API}/Users/{path}"
                )
                self.assertEqual(run.returncode, 1, run.output)


class TestConfigureAuthKeepsTheTokenOffArgv(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.runs = {
            name: _run(Path(tmp.name) / name, scenario)
            for name, scenario in SCENARIOS.items()
        }

    def test_every_scenario_finishes_against_the_stubbed_server(self) -> None:
        for name, run in self.runs.items():
            with self.subTest(scenario=name):
                self.assertEqual(run.returncode, 0, run.output)

    def test_no_container_or_curl_argv_carries_a_session_token(self) -> None:
        for name, run in self.runs.items():
            with self.subTest(scenario=name):
                self.assertEqual({argv[0] for argv in run.argvs}, {"container", "curl"})
                leaks = [
                    argv
                    for argv in run.argvs
                    if any(token in arg for arg in argv for token in (TOKEN, PIN_TOKEN))
                ]
                self.assertEqual(leaks, [])

    def test_every_authenticated_call_reads_its_header_from_a_file(self) -> None:
        for name, run in self.runs.items():
            with self.subTest(scenario=name):
                calls = [(url, header) for url, _, header in run.headers]
                self.assertEqual(sorted(calls), sorted(SCENARIOS[name].calls))

    def test_the_header_file_lives_inside_the_container(self) -> None:
        for name, run in self.runs.items():
            with self.subTest(scenario=name):
                self.assertEqual(
                    {Path(path).parent for path in run.header_files},
                    {run.container_tmp},
                )

    def test_the_token_reaches_the_header_file_on_stdin(self) -> None:
        for name, run in self.runs.items():
            with self.subTest(scenario=name):
                writes = [
                    record
                    for record in run.stdins
                    if "MediaBrowser Token" in record[-1]
                ]
                self.assertEqual(
                    [record[-1] for record in writes], SCENARIOS[name].writes
                )
                for *command, _ in writes:
                    self.assertTrue(
                        any(
                            path in arg for arg in command for path in run.header_files
                        ),
                        command,
                    )

    def test_the_header_file_is_removed_inside_the_container_on_exit(self) -> None:
        for name, run in self.runs.items():
            with self.subTest(scenario=name):
                self.assertTrue(run.header_files)
                for path in run.header_files:
                    self.assertFalse(Path(path).exists(), path)
                    touches = [
                        argv for argv in run.argvs if any(path in a for a in argv)
                    ]
                    self.assertEqual(touches[-1][:2], ["container", "exec"])


class TestConfigureAuthSetsUpSso(unittest.TestCase):
    def _phase(self, phase: str, mode: _Mode, refused_url: str = "") -> _Run:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return _run(
            Path(tmp.name), _Scenario(phase, SET_UP, [], [], *mode, refused_url)
        )

    def test_a_refused_sso_setup_stops_the_deploy_while_sso_is_the_only_way_in(
        self,
    ) -> None:
        for (mode, returncode), url in itertools.product(
            ((NATIVE_APPS_OFF, 1), (NATIVE_APPS_ON, 0)), (SSO_CONFIGURATION, BRANDING)
        ):
            with self.subTest(mode=mode, url=url):
                run = self._phase("configure", mode, url)
                self.assertEqual(run.returncode, returncode, run.output)

    def test_quotes_and_backslashes_reach_the_server_unchanged(self) -> None:
        (repositories,) = self._phase("install", NATIVE_APPS_OFF).posted(
            f"{API}/Repositories"
        )
        self.assertEqual([entry["Url"] for entry in repositories], [MANIFEST])
        run = self._phase("configure", NATIVE_APPS_OFF)
        (branding,) = run.posted(BRANDING)
        self.assertIn('action="/sso/OID/start/Keycloak"', branding["LoginDisclaimer"])
        (settings,) = run.posted(SSO_CONFIGURATION)
        provider = settings["OidConfigs"]["Keycloak"]
        self.assertEqual(
            [
                provider["OidSecret"],
                provider["OidEndpoint"],
                provider["OidClientId"],
                *provider["AdminRoles"],
                provider["RoleClaim"],
                provider["DefaultUsernameClaim"],
            ],
            [CLIENT_SECRET, *OIDC.values()],
        )


class TestConfigureAuthInstallsTheDirectoryPlugin(unittest.TestCase):
    def _server(self, existing: bool) -> tuple[Path, Path, Path]:
        """
        Args:
            existing: whether two versions of the plugin are installed.

        Returns:
            A scratch folder, the configuration of the server in it and the
            settings of the plugin.
        """
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        config = root / "config"
        plugins = config / "plugins"
        settings = plugins / "configurations" / "LDAP-Auth.xml"
        plugins.mkdir(parents=True)
        if existing:
            settings.parent.mkdir()
            settings.write_text("<PluginConfiguration/>")
            for version in ("22.0.0.0", PLUGIN_VERSION):
                installed = plugins / f"LDAP Authentication_{version}" / PLUGIN_FILE
                installed.parent.mkdir()
                installed.write_text("previous")
        return root, config, settings

    def _deploy(self, mode: _Mode, existing: bool):
        root, config, settings = self._server(existing)
        for phase in ("install", "configure"):
            run = _run(root / phase, _Scenario(phase, SET_UP, [], [], *mode), config)
            self.assertEqual(run.returncode, 0, run.output)
            yield config / "plugins", settings

    def test_an_installed_plugin_restarts_with_the_current_bind_password(self) -> None:
        for existing, asked in ((False, []), (True, ["restart"])):
            with self.subTest(existing=existing):
                root, config, settings = self._server(existing)
                run = _run(
                    root / "run",
                    _Scenario("directory", SET_UP, [], [], *DIRECTORY_ONLY),
                    config,
                )
                self.assertEqual(run.returncode, 0, run.output)
                self.assertEqual(run.output.splitlines()[-1:], asked)
                self.assertEqual(run.headers, [])
                text = settings.read_text()  # nocheck: cache-read tempdir
                written = ET.fromstring(text)  # noqa: S314 - written by the script under test
                self.assertEqual(written.findtext("LdapBindPassword"), BIND_PASSWORD)

    def test_every_phase_leaves_the_plugin_with_the_given_filter(self) -> None:
        for mode, existing in itertools.product(
            (NATIVE_APPS_ON, DIRECTORY_ONLY), (False, True)
        ):
            with self.subTest(mode=mode, existing=existing):
                for plugins, settings in self._deploy(mode, existing):
                    current = plugins / f"LDAP Authentication_{PLUGIN_VERSION}"
                    plugin = (current / PLUGIN_FILE).read_text()  # nocheck: cache-read
                    self.assertEqual(plugin, "current")
                    text = settings.read_text()  # nocheck: cache-read tempdir
                    written = ET.fromstring(text)  # noqa: S314 - written by the script under test
                    self.assertEqual(
                        written.findtext("LdapSearchFilter"), SEARCH_FILTER
                    )
                    self.assertEqual(
                        written.findtext("LdapBindPassword"), BIND_PASSWORD
                    )


if __name__ == "__main__":
    unittest.main()
