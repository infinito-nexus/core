from __future__ import annotations

import base64
import contextlib
import io
import re
import unittest
import unittest.mock as mock
import zipfile

import requests

from cli.contributing.role.official import __main__ as cli
from cli.contributing.role.official.registry import (
    INCOMPATIBLE,
    Listed,
    UnreadableError,
    bump,
    failed_reverify,
    incompatible,
    open_issue,
)
from cli.contributing.role.repository.pin import PIN_FILE
from cli.contributing.role.repository.render import CALLER, ROLES_DIR
from cli.contributing.role.submit.run import JOB_LIST_FILE
from cli.contributing.role.verify.hashes import sha256
from tests.integration.cli.contributing.role.submit._fixtures import (
    AT,
    JOB_LIST,
    TAG,
    TaggedCase,
    green_run,
)
from tests.unit.python.cli.contributing.role.repository._fixtures import (
    COMMIT,
    OTHER_COMMIT,
)
from utils.cache.yaml import load_yaml_any
from utils.github.rest import HTTPError
from utils.roles.custom import MANIFEST_FILE
from utils.roles.mapping import ROLE_FILE_META_MAIN

NEW_TAG = "v1.1.0"
NEW_COMMIT = "d" * 40
CORE_TAGS = {"v17.0.0": COMMIT}
NEWEST_CORE = {"v18.0.0": OTHER_COMMIT}


def _zip(name: str, content: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr(name, content)
    return buffer.getvalue()


def _refused(status: int) -> HTTPError:
    response = requests.Response()
    response.status_code = status
    return HTTPError(f"{status} refused", response=response)


class FakeRest:
    def __init__(self, answers: dict[str, object]) -> None:
        self.answers = answers
        self.posted: list[tuple[str, object]] = []
        self.timeout = 1

    def _answer(self, path: str) -> object:
        for prefix, answer in self.answers.items():
            if isinstance(answer, Exception) and path.startswith(prefix):
                raise answer
            if path.startswith(prefix):
                return answer
        raise AssertionError(f"unexpected request {path}")

    def get(self, path: str) -> object:
        return self._answer(path)

    def download(self, url: str) -> bytes:
        return self._answer(url)

    def post(self, path: str, body: object) -> object:
        self.posted.append((path, body))
        return {}


class OfficialCase(TaggedCase):
    def setUp(self) -> None:
        super().setUp()
        self.item = Listed(self.role, self.entry(), self.slug)
        meta_path = self.root / ROLES_DIR / self.role / ROLE_FILE_META_MAIN
        pin = (self.root / PIN_FILE).read_text(  # nocheck: cache-read
            encoding="utf-8"
        )
        meta = meta_path.read_text(  # nocheck: cache-read
            encoding="utf-8"
        )
        self.new_url = f"https://github.com/{self.slug}/actions/runs/8"
        self.runs = [green_run(self.slug, NEW_COMMIT, COMMIT, self.new_url) | {"id": 8}]
        self.artifacts = [{"archive_download_url": "https://api.example/zip"}]
        self.files = {PIN_FILE: pin, ROLE_FILE_META_MAIN: meta}
        self.download: object = _zip(JOB_LIST_FILE, JOB_LIST)

    def rest(self) -> FakeRest:
        def content(text: str) -> dict:
            return {
                "encoding": "base64",
                "content": base64.b64encode(text.encode()).decode(),
            }

        repo = f"repos/{self.slug}"
        return FakeRest(
            {
                f"{repo}/contents/{PIN_FILE}": content(self.files[PIN_FILE]),
                f"{repo}/contents/{ROLES_DIR}/{self.role}/{ROLE_FILE_META_MAIN}": (
                    content(self.files[ROLE_FILE_META_MAIN])
                ),
                f"{repo}/actions/workflows/{CALLER.name}/runs": {
                    "workflow_runs": self.runs
                },
                f"{repo}/actions/runs/8/artifacts": {"artifacts": self.artifacts},
                "https://api.example/zip": self.download,
                f"{repo}/issues": [],
            }
        )

    def bumped(self, core_tags: dict[str, str]) -> dict | None:
        tags = {TAG: self.commit, NEW_TAG: NEW_COMMIT}
        return bump(self.rest(), self.item, tags, core_tags, AT)


class TestBump(OfficialCase, unittest.TestCase):
    def test_a_green_verified_release_rewrites_pin_core_and_run(self):
        entry = self.bumped(CORE_TAGS)
        self.assertEqual(
            (NEW_TAG, NEW_COMMIT, self.new_url, sha256(JOB_LIST), "verified"),
            (
                entry["version"],
                entry["commit"],
                entry["verified"]["run"],
                entry["verified"]["jobs_sha256"],
                entry["status"],
            ),
        )

    def test_no_newer_tag_leaves_the_entry(self):
        self.assertIsNone(
            bump(self.rest(), self.item, {TAG: self.commit}, CORE_TAGS, AT)
        )

    def test_a_newer_tag_without_green_run_leaves_the_entry(self):
        self.runs = []
        self.assertIsNone(self.bumped(CORE_TAGS))

    def test_a_run_at_a_forged_core_ref_leaves_the_entry(self):
        self.runs[0]["referenced_workflows"][0]["sha"] = OTHER_COMMIT
        self.assertIsNone(self.bumped(CORE_TAGS))

    def test_a_core_pin_that_is_no_core_release_leaves_the_entry(self):
        self.assertIsNone(self.bumped({"v17.0.0": OTHER_COMMIT}))

    def test_an_expired_job_list_leaves_the_entry(self):
        self.artifacts = []
        self.assertIsNone(self.bumped(CORE_TAGS))

    def test_a_gone_job_list_download_is_unreadable(self):
        self.download = _refused(410)
        with self.assertRaisesRegex(UnreadableError, "HTTP 410"):
            self.bumped(CORE_TAGS)

    def test_an_artefact_without_job_list_is_unreadable(self):
        self.download = _zip("other.json", JOB_LIST)
        with self.assertRaisesRegex(UnreadableError, re.escape(JOB_LIST_FILE)):
            self.bumped(CORE_TAGS)


class TestDailyRun(OfficialCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.core = self.target.parent / "core"
        self.registry = self.core / MANIFEST_FILE
        self.registry.parent.mkdir(parents=True, exist_ok=True)
        self.broken = Listed("web-app-broken", self.item.entry, "a/i8-role-broken")
        self.red_url = f"https://github.com/{self.slug}/actions/runs/9"

    def run_main(
        self, bumped: object, red: object, installation: object
    ) -> tuple[int, str]:
        stderr = io.StringIO()
        with (
            mock.patch.dict("os.environ", {cli.READ_ENV: "token"}),
            mock.patch.object(cli, "core_release_tags", return_value=NEWEST_CORE),
            mock.patch.object(cli, "listed", return_value=[self.broken, self.item]),
            mock.patch.object(cli, "git_ls_remote_tag_commits", return_value={}),
            mock.patch.object(cli, "bump", side_effect=bumped),
            mock.patch.object(cli, "failed_reverify", side_effect=red),
            mock.patch.object(cli, "roles_app", return_value=object()),
            mock.patch.object(cli, "repository_rest", side_effect=installation),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(stderr),
        ):
            code = cli.main(["--repo-root", str(self.core)])
        return code, stderr.getvalue()

    def written(self) -> dict:
        return load_yaml_any(str(self.registry), default_if_missing={})

    def broken_run(self, error: Exception) -> tuple[int, str]:
        def bumped(_rest, item, *_):
            if item is self.broken:
                raise error
            return {**item.entry, "version": NEW_TAG}

        return self.run_main(bumped, lambda *_: None, lambda *_: None)

    def test_one_unreadable_role_is_reported_and_the_others_still_move(self):
        code, stderr = self.broken_run(UnreadableError("job list gone"))
        self.assertEqual(
            (0, "web-app-broken: skipped, job list gone\n", NEW_TAG),
            (code, stderr, self.written()[self.role]["version"]),
        )

    def test_one_refused_role_is_reported_and_the_others_still_move(self):
        code, stderr = self.broken_run(_refused(404))
        self.assertEqual(
            (0, "web-app-broken: skipped, GitHub answered HTTP 404\n", NEW_TAG),
            (code, stderr, self.written()[self.role]["version"]),
        )

    def incompatible_run(self, installation: object) -> tuple[int, str]:
        def red(_rest, item, *_):
            return {"html_url": self.red_url} if item is self.item else None

        return self.run_main(lambda *_: None, red, installation)

    def test_a_repository_without_the_roles_app_keeps_the_incompatible_mark(self):
        code, stderr = self.incompatible_run(_refused(404))
        missing = (
            f"{self.role}: no issue opened, the Roles App is not installed on "
            f"{self.slug}\n"
        )
        self.assertEqual(
            (0, missing, INCOMPATIBLE),
            (code, stderr, self.written()[self.role]["status"]),
        )

    def test_a_repository_with_the_roles_app_gets_the_issue(self):
        client = self.rest()
        code, stderr = self.incompatible_run(lambda *_: client)
        self.assertEqual(
            (0, "", INCOMPATIBLE, f"repos/{self.slug}/issues"),
            (code, stderr, self.written()[self.role]["status"], client.posted[0][0]),
        )


class TestReverify(OfficialCase, unittest.TestCase):
    def red(self, sha: str, conclusion: str) -> None:
        self.runs = [
            green_run(self.slug, NEW_COMMIT, sha, self.new_url)
            | {"conclusion": conclusion}
        ]

    def failed(self) -> dict | None:
        return failed_reverify(self.rest(), self.item, "v18.0.0", OTHER_COMMIT)

    def test_a_red_run_on_the_new_core_is_reported(self):
        self.red(OTHER_COMMIT, "failure")
        self.assertEqual(self.new_url, self.failed()["html_url"])

    def test_a_green_run_on_the_new_core_is_not(self):
        self.red(OTHER_COMMIT, "success")
        self.assertIsNone(self.failed())

    def test_a_red_run_on_another_core_is_not(self):
        self.red(COMMIT, "failure")
        self.assertIsNone(self.failed())

    def test_an_entry_already_incompatible_is_not_asked_again(self):
        self.red(OTHER_COMMIT, "failure")
        self.item = Listed(self.role, incompatible(self.item.entry), self.slug)
        self.assertEqual(INCOMPATIBLE, self.item.entry["status"])
        self.assertIsNone(self.failed())

    def test_an_entry_on_the_newest_core_is_not_asked(self):
        self.red(OTHER_COMMIT, "failure")
        self.assertIsNone(failed_reverify(self.rest(), self.item, "v17.0.0", COMMIT))


class TestIssue(OfficialCase, unittest.TestCase):
    def test_an_issue_is_opened_once(self):
        rest = self.rest()
        self.assertTrue(open_issue(rest, self.slug, "v18.0.0", self.new_url))
        title = rest.posted[0][1]["title"]
        rest.answers[f"repos/{self.slug}/issues"] = [{"title": title}]
        self.assertFalse(open_issue(rest, self.slug, "v18.0.0", self.new_url))
        self.assertEqual(1, len(rest.posted))


if __name__ == "__main__":
    unittest.main()
