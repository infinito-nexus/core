from __future__ import annotations

import re
import unittest

from utils.cache.files import iter_project_files_with_content
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

LOGIN = re.compile(
    r"config credentials\b(?:(?!config credentials)[^;&|])*?--server[\s=]+"
    r"(\"[^\"]*\"|'[^']*'|\{\{.*?\}\}|\S+)",
    re.DOTALL,
)
INTERNAL_URL_DEFINITION = re.compile(
    r"^\s*KEYCLOAK_SERVER_INTERNAL_URL\s*:\s*(?:[>|][-+]?\s*)?"
    r"(?:\"([^\"]*)\"|'([^']*)'|([^\s#]+))",
    re.MULTILINE,
)
LOOPBACK = re.compile(
    r"^http://(127\.0\.0\.1|localhost|\[::1\]):"
    r"(\d+|\{\{ lookup\('config', ('web-app-keycloak'|application_id), "
    r"'services\.keycloak\.ports\.internal\.http'\) \}\})$"
)
INTERNAL_URL = "{{ KEYCLOAK_SERVER_INTERNAL_URL }}"


def role_sources() -> dict[str, str]:
    return {
        path: text
        for path, text in iter_project_files_with_content(
            extensions=(".yml", ".sh", ".j2"), exclude_tests=True
        )
        if "/roles/" in path
    }


def findings(sources: dict[str, str]) -> list[str]:
    """
    Args:
        sources: file path mapped to its text.

    Returns:
        Every admin call or internal URL definition that leaves the loopback.
    """
    found = []
    for name, text in sources.items():
        for match in LOGIN.finditer(text):
            server = match.group(1).strip("\"'")
            if server != INTERNAL_URL and not LOOPBACK.match(server):
                found.append(f"{name}: kcadm logs in through {server}")
        for match in INTERNAL_URL_DEFINITION.finditer(text):
            value = next(group for group in match.groups() if group is not None)
            if not LOOPBACK.match(value):
                found.append(f"{name}: KEYCLOAK_SERVER_INTERNAL_URL is {value}")
    return found


class TestKeycloakAdminCallsLoopback(unittest.TestCase):
    def test_every_admin_call_stays_on_the_loopback(self) -> None:
        sources = role_sources()
        exposed = {
            path: text.replace(INTERNAL_URL, "https://auth.example.org")
            for path, text in sources.items()
        }
        self.assertGreater(
            len(findings(exposed)),
            len(findings(sources)),
            "no kcadm login through the internal URL found, the scan is vacuous",
        )
        self.assertEqual(findings(sources), [])

    def test_the_lint_catches_a_public_login_and_definition(self) -> None:
        public = {
            "roles/x/tasks/a.yml": "kcadm.sh config credentials --server https://auth.example.org",
            f"roles/x/{ROLE_FILE_VARS_MAIN}": 'KEYCLOAK_SERVER_INTERNAL_URL: "https://auth.example.org"\n',
        }
        loopback = {
            "roles/x/tasks/a.yml": "kcadm.sh config credentials --server "
            + INTERNAL_URL,
            f"roles/x/{ROLE_FILE_VARS_MAIN}": 'KEYCLOAK_SERVER_INTERNAL_URL: "http://127.0.0.1:8080"\n',
        }
        self.assertEqual(len(findings(public)), 2)
        self.assertEqual(findings(loopback), [])

    def test_every_yaml_quoting_of_the_definition_is_checked(self) -> None:
        path = f"roles/x/{ROLE_FILE_VARS_MAIN}"
        for value in (
            "https://auth.example.org",
            "'https://auth.example.org'",
            '"https://auth.example.org"',
        ):
            with self.subTest(value=value):
                public = {path: f"KEYCLOAK_SERVER_INTERNAL_URL: {value}\n"}
                loopback = {
                    path: "KEYCLOAK_SERVER_INTERNAL_URL: "
                    + value.replace("https://auth.example.org", "http://[::1]:8080")
                    + "\n"
                }
                self.assertEqual(len(findings(public)), 1)
                self.assertEqual(findings(loopback), [])

    def test_a_spaced_key_or_a_next_line_value_is_checked(self) -> None:
        path = f"roles/x/{ROLE_FILE_VARS_MAIN}"
        for layout in (
            "KEYCLOAK_SERVER_INTERNAL_URL : {url}\n",
            "KEYCLOAK_SERVER_INTERNAL_URL:\n  {url}\n",
            "KEYCLOAK_SERVER_INTERNAL_URL: >-\n  {url}\n",
        ):
            with self.subTest(layout=layout):
                public = {path: layout.format(url="https://auth.example.org")}
                loopback = {path: layout.format(url="http://127.0.0.1:8080")}
                self.assertEqual(len(findings(public)), 1)
                self.assertEqual(findings(loopback), [])

    def test_a_server_flag_anywhere_in_the_login_is_checked(self) -> None:
        name = "roles/x/tasks/a.yml"
        public = {
            name: "kcadm.sh config credentials --realm master --user admin "
            "--server https://auth.example.org --password x"
        }
        loopback = {
            name: "kcadm.sh config credentials --realm master --user admin "
            "--server " + INTERNAL_URL + " --password x"
        }
        self.assertEqual(len(findings(public)), 1)
        self.assertEqual(findings(loopback), [])


if __name__ == "__main__":
    unittest.main()
