from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-db-openldap/files/shell/healthcheck.sh"
FIXTURES = Path(__file__).parent / "fixtures"


class TestHealthcheck(unittest.TestCase):
    def healthy(self, server: str, overlay: str, **variables: str) -> bool:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "ldapsearch").symlink_to(FIXTURES / "ldapsearch.sh")
            done = subprocess.run(
                ["bash", str(SCRIPT)],
                env={
                    "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                    "STUB_SERVER": server,
                    "STUB_OVERLAY": overlay,
                    **variables,
                },
                capture_output=True,
                check=False,
            )
        return done.returncode == 0

    def test_a_server_without_an_answer_is_unhealthy(self) -> None:
        self.assertFalse(self.healthy("down", overlay=""))

    def test_the_overlay_is_only_asked_for_where_it_is_required(self) -> None:
        self.assertTrue(
            self.healthy("up", overlay=""),
            "a directory without memberof would never become healthy",
        )

    def test_a_required_overlay_that_is_missing_is_unhealthy(self) -> None:
        required = {"LDAP_HEALTHCHECK_REQUIRE_MEMBEROF": "true"}
        self.assertTrue(self.healthy("up", overlay="memberof", **required))
        self.assertFalse(self.healthy("up", overlay="", **required))


if __name__ == "__main__":
    unittest.main()
