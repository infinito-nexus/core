from __future__ import annotations

import re
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import iter_project_files_with_content
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ROLE_DIR = PROJECT_ROOT / "roles/web-app-keycloak"


class TestDeployAdminCallsBypassTheVhost(unittest.TestCase):
    LOGIN = re.compile(
        r"config credentials[\s\\]*--server\s+(\"[^\"]*\"|\{\{.*?\}\}|\S+)", re.DOTALL
    )
    INTERNAL_URL_DEFINITION = re.compile(
        r"^\s*KEYCLOAK_SERVER_INTERNAL_URL:\s*\"([^\"]+)\"", re.MULTILINE
    )
    LOOPBACK = re.compile(r"^http://(127\.0\.0\.1|localhost|\[::1\]):\d+$")
    PORT_LOOKUP = (
        "config",
        "web-app-keycloak",
        "services.keycloak.ports.internal.http",
    )
    INTERNAL_URL = "{{ KEYCLOAK_SERVER_INTERNAL_URL }}"

    def _sources(self, *dirs: str) -> dict[str, str]:
        return {
            path: text
            for path, text in iter_project_files_with_content(
                extensions=(".yml", ".sh", ".j2"), exclude_tests=True
            )
            if any(f"/{d}/" in path for d in dirs)
        }

    def _definitions(self) -> list[tuple[str, str]]:
        return [
            (name, match.group(1))
            for name, text in self._sources("roles", "group_vars").items()
            for match in self.INTERNAL_URL_DEFINITION.finditer(text)
        ]

    def _render(self, definition: str, port: int) -> str:
        def lookup(*args: str) -> int:
            if args != self.PORT_LOOKUP:
                raise AssertionError(f"unexpected lookup {args}")
            return port

        return (
            Environment(undefined=StrictUndefined, autoescape=select_autoescape())
            .from_string(definition)
            .render(lookup=lookup)
        )

    def _follows_the_configured_port(self, definition: str) -> bool:
        urls = {port: self._render(definition, port) for port in (8080, 18080)}
        return all(
            self.LOOPBACK.match(url) and url.endswith(f":{port}")
            for port, url in urls.items()
        )

    def test_every_kcadm_login_targets_the_internal_url(self):  # nocheck: test.text-presence -- repository-wide lint over every role source  # fmt: skip
        servers = [
            (name, match.group(1).strip('"'))
            for name, text in self._sources("roles").items()
            for match in self.LOGIN.finditer(text)
        ]
        self.assertTrue(servers, "no kcadm login found, the scan is vacuous")
        for name, server in servers:
            with self.subTest(source=name, server=server):
                self.assertEqual(
                    server,
                    self.INTERNAL_URL,
                    f"{name} logs kcadm in through {server}; use "
                    f"{self.INTERNAL_URL}, the Keycloak container's own loopback, "
                    "so no login crosses the public vhost and its admin access class",
                )

    def test_the_internal_url_is_defined_once(self):  # nocheck: test.text-presence -- repository-wide lint over every role source  # fmt: skip
        definitions = self._definitions()
        self.assertEqual(len(definitions), 1, definitions)

    def test_the_internal_url_follows_the_configured_keycloak_port(self):  # nocheck: test.text-presence -- repository-wide lint over every role source  # fmt: skip
        for name, definition in self._definitions():
            with self.subTest(source=name):
                self.assertTrue(
                    self._follows_the_configured_port(definition), definition
                )

    def test_negative_control_a_pinned_port_does_not_follow_the_config(self):
        self.assertFalse(self._follows_the_configured_port("http://127.0.0.1:8080"))

    def test_the_configured_port_exists(self):
        services = load_yaml(ROLE_DIR / ROLE_FILE_META_SERVICES)
        self.assertIsInstance(services["keycloak"]["ports"]["internal"]["http"], int)


if __name__ == "__main__":
    unittest.main()
