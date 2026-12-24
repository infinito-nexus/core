from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = (
    PROJECT_ROOT
    / "roles/web-app-nextcloud/files/shell/addons/mattermost/provision_oauth_app.sh"
)
CURL = Path(__file__).parent / "fixtures" / "_curl.py"
LIST = "GET http://localhost:8065/api/v4/oauth/apps"
CREATE = "POST http://localhost:8065/api/v4/oauth/apps"
LOGIN = "POST http://localhost:8065/api/v4/users/login"
TOKEN = {"MM_TOKEN": "admin-token"}
PASSWORD = {"MM_ADMIN_LOGIN": "administrator", "MM_ADMIN_PASS": "admin-password"}
SESSION = "HTTP/1.1 200 OK\r\nToken: session-token\r\nVary: Origin\r\n\r\n{}"
OURS = {"id": "nc-id", "name": "Nextcloud", "client_secret": "nc-secret"}


class TestProvisionOauthApp(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        (self.scratch / "curl").symlink_to(CURL)

    def provision(
        self, access: dict[str, str], answers: dict[str, str]
    ) -> subprocess.CompletedProcess[str]:
        """
        Args:
            access: the variables that carry the token or the password.
            answers: per ``<method> <url>``, what the server sends back.
        """
        return subprocess.run(
            ["bash", "-s"],
            input=read_text(str(SCRIPT)),
            capture_output=True,
            check=False,
            env={
                "PATH": f"{self.scratch}{os.pathsep}{os.environ['PATH']}",
                "STUB_ANSWERS": json.dumps(answers),
                "STUB_LOG": str(self.scratch / "log"),
                "MM_LOCAL_URL": "http://localhost:8065/",
                "MM_APP_NAME": "Nextcloud",
                "MM_HOMEPAGE": "https://cloud.example",
                "NC_BASE_URL": "https://cloud.example/",
                "NC_REDIRECT_PATH": "/apps/integration_mattermost/oauth-redirect",
                **access,
            },
            text=True,
        )

    def calls(self) -> list[dict[str, Any]]:
        log = self.scratch / "log"
        if not log.exists():
            return []
        text = log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        return [json.loads(line) for line in text.splitlines()]

    def test_the_app_that_carries_exactly_our_name_is_reused(self) -> None:
        other = {"id": "t-id", "name": "Nextcloud Test", "client_secret": "t-secret"}
        done = self.provision(TOKEN, {LIST: json.dumps([other, OURS])})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            done.stdout.splitlines(), ["CLIENT_ID=nc-id", "CLIENT_SECRET=nc-secret"]
        )
        self.assertEqual([call["request"] for call in self.calls()], [LIST])

    def test_a_missing_app_is_created_for_both_forms_of_the_redirect(self) -> None:
        done = self.provision(TOKEN, {LIST: "[]", CREATE: json.dumps(OURS)})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            done.stdout.splitlines(), ["CLIENT_ID=nc-id", "CLIENT_SECRET=nc-secret"]
        )
        (sent,) = self.calls()[-1]["body"]
        app = json.loads(sent)
        self.assertEqual(app["name"], "Nextcloud")
        self.assertEqual(
            sorted(app["callback_urls"]),
            [
                "https://cloud.example/apps/integration_mattermost/oauth-redirect",
                "https://cloud.example/index.php/apps/integration_mattermost/oauth-redirect",
            ],
        )

    def test_an_error_in_place_of_the_new_app_prints_no_credentials(self) -> None:
        error = {"id": "api.context.permissions.app_error", "status_code": 403}
        done = self.provision(TOKEN, {LIST: "[]", CREATE: json.dumps(error)})
        self.assertEqual(done.stdout, "")
        self.assertNotEqual(done.returncode, 0)

    def test_the_session_token_of_the_login_opens_the_later_calls(self) -> None:
        done = self.provision(PASSWORD, {LOGIN: SESSION, LIST: json.dumps([OURS])})
        self.assertEqual(done.returncode, 0, done.stderr)
        (header,) = self.calls()[-1]["headers"]
        self.assertEqual(
            header.removesuffix("\n"), "Authorization: Bearer session-token"
        )

    def test_a_refused_login_ends_the_run_before_any_app_is_asked_for(self) -> None:
        done = self.provision(
            PASSWORD, {LOGIN: "HTTP/1.1 401 Unauthorized\r\n\r\n{}", LIST: "[]"}
        )
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertEqual([call["request"] for call in self.calls()], [LOGIN])

    def test_token_and_password_stay_out_of_every_argument(self) -> None:
        self.provision(PASSWORD, {LOGIN: SESSION, LIST: "[]", CREATE: json.dumps(OURS)})
        calls = self.calls()
        self.assertEqual([call["request"] for call in calls], [LOGIN, LIST, CREATE])
        for call in calls:
            with self.subTest(request=call["request"]):
                arguments = " ".join(call["argv"])
                self.assertNotIn("admin-password", arguments)
                self.assertNotIn("session-token", arguments)


if __name__ == "__main__":
    unittest.main()
