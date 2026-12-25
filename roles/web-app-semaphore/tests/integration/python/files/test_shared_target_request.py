import json
import os
import shutil
import subprocess
import unittest

from . import PROJECT_ROOT

FIXTURE = (
    PROJECT_ROOT / "roles/web-app-semaphore/tests/e2e/playwright/workspace-fixture.js"
)
PERSONA_UTILS = PROJECT_ROOT / "roles/test-e2e-playwright/files/personas/utils"
INTERNALS = PROJECT_ROOT / "tests/unit/javascript/utils/internals.js"
DRIVER = (
    PROJECT_ROOT
    / "roles/web-app-semaphore/tests/integration/python/fixtures/shared_target_request.js"
)
NAME = "auth.pw.ws-00000000-0000-4000-8000-000000000000.ws.main.example.invalid"


@unittest.skipUnless(shutil.which("node"), "node is not available in PATH")
class TestSharedTargetRequestReachesTheTarget(unittest.TestCase):
    def _run(self, scenario: str) -> dict:
        """Args:
            scenario: `pinned` posts through `sharedTargetRequest`, `outside` posts through it to a host outside its origin, `token` asks for an admin token with the shared persona helper through it, `by-name` posts from plain Node, which resolves the instance name.

        Returns:
            `seen`, the SNI names the stand-in target at 127.0.0.1 received, and `outcome`, the error message of the post.
        """
        proc = subprocess.run(
            ["node", str(DRIVER)],
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "SCENARIO": scenario,
                "NAME": NAME,
                "FIXTURE": str(FIXTURE),
                "INTERNALS": str(INTERNALS),
                "PERSONA_UTILS": str(PERSONA_UTILS),
            },
            timeout=60,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_the_instance_name_reaches_the_target_address_as_sni(self) -> None:
        self.assertEqual(self._run("pinned")["seen"], [NAME])

    def test_the_persona_token_helper_posts_through_the_client(self) -> None:
        result = self._run("token")
        self.assertEqual(result["seen"], [NAME])
        self.assertRegex(
            result["outcome"], "^POST .*/realms/master/protocol/openid-connect/token "
        )

    def test_a_url_outside_the_origin_never_connects(self) -> None:
        result = self._run("outside")
        self.assertEqual(result["seen"], [])
        self.assertNotEqual(result["outcome"], "answered")

    def test_negative_control_a_request_by_name_misses_the_target(self) -> None:
        self.assertEqual(self._run("by-name")["seen"], [])


if __name__ == "__main__":
    unittest.main()
