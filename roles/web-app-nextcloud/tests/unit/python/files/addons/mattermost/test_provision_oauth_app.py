from __future__ import annotations

import contextlib
import io
import json
import runpy
import unittest
from email.message import Message
from unittest.mock import MagicMock, patch

from utils.cache.files import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT
    / "roles/web-app-nextcloud/files/python/addons/mattermost/provision_oauth_app.py"
)
APP = {"name": "Nextcloud", "id": "app-id", "client_secret": "app-key"}
ENV = {
    "MM_LOCAL_URL": "http://localhost:8065/",
    "MM_TOKEN": "admin",
    "MM_APP_NAME": "Nextcloud",
    "NC_BASE_URL": "https://cloud.test/",
    "NC_REDIRECT_PATH": "/apps/integration_mattermost/oauth-redirect",
    "MM_HOMEPAGE": "https://cloud.test",
}


class TestProvisionOauthApp(unittest.TestCase):
    def _run(self, *answers: object, **env: str) -> tuple[object, list[str], list]:
        """
        Args:
            answers: the JSON bodies Mattermost answers with, in order.
            env: settings that replace the usual ones.

        Returns:
            The exit code, the printed lines and the requests sent.
        """
        replies = []
        for answer in answers:
            reply = MagicMock(headers=Message())
            reply.read.return_value = json.dumps(answer).encode()
            reply.__enter__.return_value = reply
            replies.append(reply)
        out = io.StringIO()
        with (
            patch.dict("os.environ", {**ENV, **env}),
            patch("urllib.request.urlopen", side_effect=replies) as opened,
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            try:
                runpy.run_path(str(SCRIPT))
                code = 0
            except SystemExit as stop:
                code = stop.code
        requests = [call.args[0] for call in opened.call_args_list]
        return code, out.getvalue().splitlines(), requests

    def test_an_existing_app_is_taken_as_it_is(self) -> None:
        code, lines, requests = self._run([{"name": "Other"}, APP])
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["CLIENT_ID=app-id", "CLIENT_SECRET=app-key"])
        self.assertEqual([request.method for request in requests], ["GET"])

    def test_a_missing_app_is_created_with_both_callbacks(self) -> None:
        code, lines, requests = self._run([], APP)
        self.assertEqual((code, lines[0]), (0, "CLIENT_ID=app-id"))
        path = ENV["NC_REDIRECT_PATH"]
        self.assertEqual(
            json.loads(requests[1].data)["callback_urls"],
            [f"https://cloud.test{path}", f"https://cloud.test/index.php{path}"],
        )

    def test_an_answer_without_credentials_fails(self) -> None:
        self.assertEqual(self._run([], {"message": "no"})[:2], (1, []))

    def test_a_refused_login_fails_before_any_app_is_read(self) -> None:
        code, lines, requests = self._run(
            {}, MM_TOKEN="", MM_ADMIN_LOGIN="admin", MM_ADMIN_PASS="wrong"
        )
        self.assertEqual((code, lines, len(requests)), (1, [], 1))


if __name__ == "__main__":
    unittest.main()
