# covers: roles/web-app-stalwart/**
"""A deploy without the sign-in through Keycloak needs no Keycloak.

An earlier deploy pointed Stalwart at Keycloak. The steps of the shipped
``manager_ops.yml`` up to the first reload run in real Ansible against a
stand-in Stalwart, whose reload hangs while its settings name an issuer that
does not answer.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-stalwart"
CONTAINER = Path(__file__).parent / "fixtures" / "_stalwart_container.py"
API_ANSWERS = "01_wait_for_api.yml"
FIRST_RELOAD = "security.yml"
RELOAD = ["x:Action/set"]
ISSUER = "https://auth.example/realms/example"
DESCRIPTION = "Keycloak SSO (example)"
KEYCLOAK = {
    "id": "kc",
    "@type": "Oidc",
    "description": DESCRIPTION,
    "issuerUrl": ISSUER,
}
BEFORE_TLS = {**KEYCLOAK, "id": "kc-http", "issuerUrl": ISSUER.replace("https", "http")}
FOREIGN = {
    "id": "own",
    "@type": "Oidc",
    "description": "Partner",
    "issuerUrl": "https://login.partner.example",
}
ROLES = {"defaultUserRoleIds": {"r1": True}}
ROLE_VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))


def _steps() -> list[dict]:
    """Returns:
    What ``manager_ops.yml`` includes after Stalwart answers and up to the
    step that reloads the settings, each with its own condition.
    """
    included = [
        (task["include_tasks"], task.get("when", True))
        for task in load_yaml_any(str(ROLE / "tasks" / "manager_ops.yml"))
        if "include_tasks" in task
    ]
    names = [name for name, _ in included]
    return [
        {
            "name": f"Run {name}",
            "ansible.builtin.include_role": {"name": ROLE.name, "tasks_from": name},
            "when": when,
        }
        for name, when in included[
            names.index(API_ANSWERS) + 1 : names.index(FIRST_RELOAD) + 1
        ]
    ]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestOidcOff(unittest.TestCase):
    def deploy(
        self,
        directories: list[dict],
        signs_in_through: str | None,
        *,
        sso: bool = False,
        ban: str = "1d",
    ) -> tuple[dict, list[list[str]]]:
        """Args:
            directories: the directories in Stalwart's settings.
            signs_in_through: the id of the one it signs in through, if any.
            sso: whether the inventory asks for the sign-in through Keycloak.
            ban: the ban period in the settings; the inventory asks for 1d.

        Returns:
            The settings after the deploy and the calls Stalwart received.
        """
        named = {"directoryId": signs_in_through} if signs_in_through else {}
        refused = ROLE_VARS["STALWART_REFUSED_SIGN_IN_LEVEL"]
        settings = {
            "unreachable": [] if sso else [ISSUER, BEFORE_TLS["issuerUrl"]],
            "Directory": directories,
            "Authentication": [{"id": "singleton", **ROLES, **named}],
            "Tracer": [{"id": "console", **ROLE_VARS["STALWART_CONSOLE_TRACER"]}],
            "EventTracingLevel": [
                {"id": event, "event": event, "level": refused["level"]}
                for event in refused["events"]
            ],
            "Security": [{"id": "singleton", "banPeriod": ban}],
            "AllowedIp": [],
            "Http": [{"id": "singleton"}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "settings.json"
            store.write_text(json.dumps(settings), encoding="utf-8")
            (Path(tmp) / "tasks").symlink_to(PROJECT_ROOT / "tasks")
            run = play_with_fake_container(
                Path(tmp),
                CONTAINER,
                _steps(),
                {
                    "application_id": ROLE.name,
                    "MASK_CREDENTIALS_IN_LOGS": False,
                    "OIDC": {"CLIENT": {"ISSUER_URL": ISSUER, "REALM": "example"}},
                    "STALWART_CONTAINER_ADDRESS": "stalwart",
                    "STALWART_JMAP_URL": "http://localhost:8080/jmap/",
                    "STALWART_ADMIN_USER": "recovery",
                    "STALWART_ADMIN_PASSWORD": "secret",
                    "STALWART_SSO_ENABLED": sso,
                    "STALWART_BAN_PERIODS": {"banPeriod": "1d"},
                    "STALWART_ALLOWED_IPS": [],
                    "STALWART_HTTP_SETTINGS": {},
                },
            )
            self.assertEqual(run["rc"], 0, run["output"][-3000:])
            left = json.loads(store.read_text())  # nocheck: cache-read tempdir
        return left, run["calls"]

    def test_a_deploy_passes_although_keycloak_is_gone(self) -> None:
        left, calls = self.deploy([KEYCLOAK], "kc", ban="1h")
        self.assertEqual(left["Directory"], [])
        self.assertEqual(left["Authentication"], [{"id": "singleton", **ROLES}])
        self.assertEqual(left["Security"][0]["banPeriod"], "1d")
        self.assertIn(RELOAD, calls)

    def test_the_running_server_leaves_keycloak_without_another_change(self) -> None:
        _, calls = self.deploy([KEYCLOAK], "kc")
        self.assertEqual(calls.count(RELOAD), 1)

    def test_a_directory_from_before_an_address_change_goes_too(self) -> None:
        left, _ = self.deploy([BEFORE_TLS, KEYCLOAK], "kc")
        self.assertEqual(left["Directory"], [])

    def test_a_directory_of_the_administrator_stays_in_use(self) -> None:
        left, _ = self.deploy([KEYCLOAK, FOREIGN], "own")
        self.assertEqual(left["Directory"], [FOREIGN])
        self.assertEqual(left["Authentication"][0]["directoryId"], "own")

    def test_a_server_that_never_knew_keycloak_is_only_read(self) -> None:
        _, calls = self.deploy([], None)
        self.assertEqual([call for call in calls if call[0].endswith("/set")], [])

    def test_the_sign_in_through_keycloak_stays_while_it_is_wanted(self) -> None:
        left, _ = self.deploy([KEYCLOAK], "kc", sso=True)
        self.assertEqual(left["Directory"], [KEYCLOAK])
        self.assertEqual(left["Authentication"][0]["directoryId"], "kc")


if __name__ == "__main__":
    unittest.main()
