from __future__ import annotations

import re
import unittest

from utils.cache.files import iter_project_files_with_content


class TestDeployAdminCallsBypassTheVhost(unittest.TestCase):
    LOGIN = re.compile(
        r"config credentials[\s\\]*--server\s+(\"[^\"]*\"|\{\{.*?\}\}|\S+)", re.DOTALL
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
                    "so no login crosses the public vhost and its admin allowlist",
                )


if __name__ == "__main__":
    unittest.main()
