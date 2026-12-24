# covers: meta/distros.yml
from __future__ import annotations

import contextlib
import http.client
import io
import subprocess
import tempfile
import unittest
import unittest.mock as mock
import urllib.error
from email.message import Message
from pathlib import Path

from utils.cache.files import read_text
from utils.update import upstream as module

ROLE = "web-app-example"
APPSTORE = Path(__file__).parent / "fixtures/nextcloud_appstore"
PRINTED = subprocess.CompletedProcess([], 0, stdout="1.2.3\n", stderr="")


class TestRegistryV2Tags(unittest.TestCase):
    def test_a_realm_other_than_https_is_never_read(self) -> None:
        for realm in ("file:///tmp/token.json", "http://169.254.169.254/token"):
            headers = Message()
            headers["WWW-Authenticate"] = f'Bearer realm="{realm}",service="reg"'
            denied = urllib.error.HTTPError(
                "https://reg.example/v2", 401, "err", headers, io.BytesIO(b"")
            )
            with (
                self.subTest(realm=realm),
                mock.patch.object(module, "get", side_effect=denied) as get,
            ):
                self.assertEqual(module.registry_v2_tags("reg.example/foo/bar"), [])
                self.assertEqual(
                    [call.args[0] for call in get.call_args_list],
                    ["https://reg.example/v2/foo/bar/tags/list"],
                )

    def test_a_challenge_is_answered_with_the_token_of_its_https_realm(self) -> None:
        headers = Message()
        headers["WWW-Authenticate"] = (
            'Bearer realm="https://auth.example/token",service="reg"'
        )
        denied = urllib.error.HTTPError(
            "https://reg.example/v2", 401, "err", headers, io.BytesIO(b"")
        )
        answers = [denied, '{"token": "t0k"}', '{"tags": ["1.0.0", "1.1.0"]}']

        def get(url, headers=None):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with mock.patch.object(module, "get", side_effect=get) as fetched:
            self.assertEqual(
                module.registry_v2_tags("reg.example/foo/bar"), ["1.0.0", "1.1.0"]
            )
        self.assertEqual(
            [call.args for call in fetched.call_args_list],
            [
                ("https://reg.example/v2/foo/bar/tags/list",),
                ("https://auth.example/token?service=reg",),
                (
                    "https://reg.example/v2/foo/bar/tags/list",
                    {"Authorization": "Bearer t0k"},
                ),
            ],
        )


class TestDockerhubNamedTags(unittest.TestCase):
    REGISTRY = ("1.6.0-apache", "1.6.0-fpm", "1.7.0-apache", "latest")

    def _named(self, hub) -> tuple[list[str], mock.MagicMock]:
        with (
            mock.patch.object(module, "get", side_effect=hub),
            mock.patch.object(
                module, "fetch_registry_tags", return_value=list(self.REGISTRY)
            ) as listed,
        ):
            found = module.dockerhub_named_tags("roundcube/roundcubemail", "apache")
        return found, listed

    def test_a_rate_limited_hub_falls_back_to_the_filtered_registry(self) -> None:
        limited = urllib.error.HTTPError("url", 429, "Too Many Requests", {}, None)
        found, listed = self._named(limited)
        self.assertEqual(found, ["1.6.0-apache", "1.7.0-apache"])
        listed.assert_called_once_with("roundcube/roundcubemail")

    def test_a_truncated_hub_answer_falls_back_to_the_filtered_registry(self) -> None:
        found, listed = self._named(http.client.IncompleteRead(b"{"))
        self.assertEqual(found, ["1.6.0-apache", "1.7.0-apache"])
        listed.assert_called_once_with("roundcube/roundcubemail")

    def test_a_readable_hub_is_not_replaced(self) -> None:
        found, listed = self._named([b'{"results": [{"name": "1.8.0-apache"}]}'])
        self.assertEqual(found, ["1.8.0-apache"])
        listed.assert_not_called()


class TestNpmVersions(unittest.TestCase):
    def test_every_published_version_is_listed(self) -> None:
        with mock.patch.object(
            module, "get", return_value='{"versions": {"1.0.0": {}, "2.0.0": {}}}'
        ):
            self.assertEqual(module.npm_versions("example"), ["1.0.0", "2.0.0"])

    def test_an_unreachable_registry_lists_nothing(self) -> None:
        with mock.patch.object(module, "get", side_effect=OSError("down")):
            self.assertEqual(module.npm_versions("example"), [])


class TestNextcloudAppVersions(unittest.TestCase):
    def _versions(self, app_id: str, **answer) -> tuple[list[str], str]:
        stderr = io.StringIO()
        with (
            mock.patch.object(module, "document", **answer),
            contextlib.redirect_stderr(stderr),
        ):
            return module.nextcloud_app_versions(app_id, 34), stderr.getvalue()

    def test_the_supported_releases_are_listed(self) -> None:
        listing = read_text(str(APPSTORE / "apps.json"))
        self.assertEqual(
            self._versions("demo", return_value=listing), (["3.1.0", "3.0.0"], "")
        )

    def test_an_app_gone_from_the_store_lists_nothing_and_says_so(self) -> None:
        listing = read_text(str(APPSTORE / "apps.json"))
        versions, stderr = self._versions("gone", return_value=listing)
        self.assertEqual(versions, [])
        self.assertIn("WARN gone", stderr)
        self.assertIn("the store lists no app 'gone'", stderr)

    def test_a_broken_answer_lists_nothing_and_says_so(self) -> None:
        for body in (
            read_text(str(APPSTORE / "broken.txt")),
            '{"detail": "Request was throttled."}',
            '[{"id": "demo"}]',
            "",
        ):
            with self.subTest(body=body[:30]):
                versions, stderr = self._versions("demo", return_value=body)
                self.assertEqual(versions, [])
                self.assertIn("WARN demo: no release read from", stderr)

    def test_an_unreachable_store_lists_nothing_and_says_so(self) -> None:
        for error in (OSError("down"), http.client.IncompleteRead(b"[")):
            with self.subTest(error=error):
                versions, stderr = self._versions("demo", side_effect=error)
                self.assertEqual(versions, [])
                self.assertIn(type(error).__name__, stderr)


class TestScriptVersions(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.script = self.root / "roles" / ROLE / "files" / "latest.sh"
        self.foreign = self.root / "roles" / "web-app-other" / "latest.sh"
        for script in (self.script, self.foreign):
            script.parent.mkdir(parents=True)
            script.write_text("#!/bin/sh\n", encoding="utf-8")
        (self.script.parent / "out.sh").symlink_to(self.foreign)

    def _versions(self, path: str):
        stderr = io.StringIO()
        with (
            mock.patch.object(module.subprocess, "run", return_value=PRINTED) as run,
            contextlib.redirect_stderr(stderr),
        ):
            versions = module.script_versions(self.root, ROLE, path, "1.0.0")
        return versions, run, stderr.getvalue()

    def test_a_script_inside_its_role_runs_with_the_pin(self) -> None:
        versions, run, stderr = self._versions("files/latest.sh")
        self.assertEqual(versions, ["1.2.3"])
        self.assertEqual(run.call_args.args[0], [str(self.script.resolve()), "1.0.0"])
        self.assertEqual(stderr, "")

    def test_a_path_leaving_its_role_is_refused_before_anything_runs(self) -> None:
        for path in (
            str(self.foreign),
            "../web-app-other/latest.sh",
            "files/out.sh",
            "files",
            "files/missing.sh",
        ):
            with self.subTest(path=path):
                versions, run, stderr = self._versions(path)
                self.assertEqual(versions, [])
                run.assert_not_called()
                self.assertIn(f"refusing update script '{path}'", stderr)


if __name__ == "__main__":
    unittest.main()
