# covers: roles/sys-front-crawlers/** roles/svc-prx-openresty/meta/services.yml utils/**
from __future__ import annotations

import importlib
import shutil
import unittest

helper = importlib.import_module(
    "roles.sys-front-crawlers.tests.integration.python.files._proxy"
)

SESSION = "i_like_gitea=alice"
REMEMBER = "gitea_incredible=alice"
PASSWORD = "Basic alice"
MACHINES = {
    "git clone": "/alice/project.git/info/refs?service=git-upload-pack",
    "git fetch": "/alice/project.git/git-upload-pack",
    "git push": "/alice/project/git-receive-pack",
    "git over plain files": "/alice/project/objects/info/packs",
    "go modules": "/alice/project?go-get=1",
    "feed of a person": "/alice.rss",
    "feed of a repository": "/alice/project.atom",
    "feed of the releases": "/alice/project/releases.rss",
    "feed of the tags": "/alice/project/tags.atom",
    "file of a release": "/alice/project/releases/download/v1/app.zip",
    "file of a comment": "/attachments/8f2c1a00-0000-4000-8000-000000000000",
    "keys of a person": "/alice.keys",
    "signing keys of a person": "/alice.gpg",
    "picture of a person": "/alice.png",
    "badge on a foreign page": "/alice/project/actions/workflows/build/badge.svg",
    "federation, find a person": "/.well-known/webfinger?resource=acct:alice@example",
    "federation, read a person": "/api/v1/activitypub/user-id/1",
    "health of the application": "/api/healthz",
    "description of the API": "/openapi3.v1.json",
    "older description of the API": "/swagger.v1.json",
    "list of the public pages": "/sitemap.xml",
    "repositories in that list": "/explore/repos/sitemap-1.xml",
    "people in that list": "/explore/users/sitemap-1.xml",
}
OPEN = {
    "large file of git": "/alice/project.git/info/lfs/objects/8f2c1a",
    "layer of an image": "/v2/alice/app/blobs/sha256:8f2c1a",
    "package": "/api/packages/alice/npm/app",
    "job of a runner": "/api/actions/runner.v1.RunnerService/FetchTask",
    "report of a job in its frame": "/-/actions/artifacts/7/1767000000/c2ln/index.html",
    "result of a job": (
        "/twirp/github.actions.results.api.v1.ArtifactService/CreateArtifact"
    ),
}
PAGES = (
    "/alice",
    "/alice?go-get=1",
    "/alice/project",
    "/alice/project/issues?page=2",
    "/alice/project/pulls/1/files",
    "/alice/project/commit/8f2c1a.patch",
    "/alice/project/compare/main...next",
    "/alice/project/rss/branch/main",
    "/alice/project/archive/main.zip",
    "/alice/project/src/branch/main/info/refs",
    "/alice/project/issues?go-get=1&page=2",
    "/explore/repos",
)


@unittest.skipUnless(shutil.which("luajit"), "luajit runs the code of the proxy")
class TestGiteaBehindTheProtection(unittest.TestCase):
    def _proxy(self, check: bool) -> helper.Proxy:
        crawlers = helper.services_of("web-app-gitea")["gitea"]["crawlers"]
        rules = helper.rules_of(
            "web-app-gitea", crawlers | {"check": {"enabled": check}}
        )
        return helper.Proxy(rules, sessions=(SESSION,), tokens={PASSWORD: 404})

    def test_machines_never_meet_the_check_page(self) -> None:
        with self._proxy(check=True) as front:
            for name, uri in MACHINES.items():
                with self.subTest(name):
                    answer = front.visit(uri)
                    self.assertEqual((answer.outcome, answer.way), ("app", "machines"))

    def test_machines_with_a_token_of_their_own_meet_no_limit(self) -> None:
        with self._proxy(check=True) as front:
            for name, uri in OPEN.items():
                with self.subTest(name):
                    answers = [
                        front.visit(uri, authorization="Bearer of a job")
                        for _ in range(500)
                    ]
                    self.assertEqual({answer.outcome for answer in answers}, {"app"})
                    self.assertEqual(front.questions, [])

    def test_git_with_a_password_gets_through_a_full_limit(self) -> None:
        clone = MACHINES["git clone"]
        with self._proxy(check=False) as front:
            for number in range(300):
                front.visit(clone, address=f"198.51.{number // 250}.{number % 250}")
            first = front.visit(clone)
            second = front.visit(clone, authorization=PASSWORD)
        self.assertEqual((first.status, first.detail), ("401", 'Basic realm="Gitea"'))
        self.assertEqual(second.outcome, "app")

    def test_a_visitor_reads_on_after_a_page_with_many_pictures(self) -> None:
        pictures = [f"/alice/project/raw/branch/main/{n}.png" for n in range(20)]
        with self._proxy(check=False) as front:
            for uri in ("/alice/project", *pictures):
                front.visit(uri)
            self.assertEqual(front.visit("/bob/project", at=1).outcome, "app")

    def test_pages_for_people_meet_it(self) -> None:
        with self._proxy(check=True) as front:
            for uri in PAGES:
                with self.subTest(uri):
                    answer = front.visit(uri)
                    self.assertEqual(
                        (answer.outcome, answer.way), ("redirect", "pages")
                    )

    def test_crawlers_on_the_pages_leave_git_the_feeds_and_the_sign_in_open(
        self,
    ) -> None:
        with self._proxy(check=False) as front:
            crowd = [
                front.visit(PAGES[number % len(PAGES)], address=f"198.51.100.{number}")
                for number in range(200)
            ]
            others = {
                name: front.visit(uri).outcome
                for name, uri in (MACHINES | {"sign-in": "/user/login"}).items()
            }
        self.assertEqual(crowd[-1].outcome, "busy")
        self.assertEqual(others, dict.fromkeys(others, "app"))

    def test_people_with_a_session_or_a_token_pass(self) -> None:
        with self._proxy(check=True) as front:
            session = front.visit("/alice/project", cookie=SESSION)
            token = front.visit("/alice/project", authorization=PASSWORD)
        self.assertEqual((session.outcome, token.outcome), ("app", "app"))
        self.assertEqual(
            [question.path for question in front.questions],
            ["/notifications/new", "/api/v1/token"],
        )

    def test_a_person_who_chose_to_stay_signed_in_gets_a_new_session(self) -> None:
        with self._proxy(check=True) as front:
            answer = front.visit("/alice/project", cookie=REMEMBER)
        self.assertEqual(
            (answer.outcome, answer.detail),
            ("redirect", "/user/login?redirect_to=%2Falice%2Fproject"),
        )


if __name__ == "__main__":
    unittest.main()
