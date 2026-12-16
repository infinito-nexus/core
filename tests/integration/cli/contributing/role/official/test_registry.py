from __future__ import annotations

import base64
import io
import unittest
import zipfile

from cli.contributing.role.official.registry import (
    INCOMPATIBLE,
    Listed,
    bump,
    failed_reverify,
    incompatible,
    open_issue,
)
from cli.contributing.role.repository.render import CALLER, PIN_FILE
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

NEW_TAG = "v1.1.0"
NEW_COMMIT = "d" * 40
CORE_TAGS = {"v17.0.0": COMMIT}


def _zip(content: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr(JOB_LIST_FILE, content)
    return buffer.getvalue()


class FakeRest:
    def __init__(self, answers: dict[str, object]) -> None:
        self.answers = answers
        self.posted: list[tuple[str, object]] = []
        self.timeout = 1

    def _answer(self, path: str) -> object:
        for prefix, answer in self.answers.items():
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
        meta_path = self.root / "roles" / self.role / "meta" / "main.yml"
        pin = (
            self.root / PIN_FILE
        ).read_text(  # nocheck: cache-read
            encoding="utf-8"
        )
        meta = meta_path.read_text(  # nocheck: cache-read
            encoding="utf-8"
        )
        self.new_url = f"https://github.com/{self.slug}/actions/runs/8"
        self.runs = [green_run(self.slug, NEW_COMMIT, COMMIT, self.new_url) | {"id": 8}]
        self.artifacts = [{"archive_download_url": "https://api.example/zip"}]
        self.files = {"infinito.yml": pin, "meta/main.yml": meta}

    def rest(self) -> FakeRest:
        def content(text: str) -> dict:
            return {
                "encoding": "base64",
                "content": base64.b64encode(text.encode()).decode(),
            }

        repo = f"repos/{self.slug}"
        return FakeRest(
            {
                f"{repo}/contents/{PIN_FILE}": content(self.files["infinito.yml"]),
                f"{repo}/contents/roles/{self.role}/meta/main.yml": content(
                    self.files["meta/main.yml"]
                ),
                f"{repo}/actions/workflows/{CALLER.name}/runs": {
                    "workflow_runs": self.runs
                },
                f"{repo}/actions/runs/8/artifacts": {"artifacts": self.artifacts},
                "https://api.example/zip": _zip(JOB_LIST),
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
