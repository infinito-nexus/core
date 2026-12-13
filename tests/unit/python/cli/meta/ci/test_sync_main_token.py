from __future__ import annotations

import contextlib
import io
import subprocess
import unittest
from urllib.parse import parse_qs, urlsplit

from cli.meta.ci import sync_main_token as wizard

REPO = "acme/infinito-nexus-core"
TOKEN = "github_pat_11SECRETBODY"


class FakeGh:
    def __init__(
        self,
        logged_in: bool = True,
        stored: str = "",
        seen: str = REPO,
        set_fails: bool = False,
    ):
        self.logged_in = logged_in
        self.stored = stored
        self.seen = seen
        self.set_fails = set_fails
        self.calls: list[tuple[list[str], str | None, str | None]] = []

    def __call__(self, args, stdin, token):
        self.calls.append((list(args), stdin, token))
        stdout, code = "", 0
        if args[:2] == ["auth", "status"]:
            code = 0 if self.logged_in else 1
        elif args[:2] == ["secret", "list"]:
            stdout = self.stored
        elif args[:2] == ["api", f"/repos/{REPO}"]:
            stdout, code = (f"{self.seen}\n", 0) if self.seen else ("", 1)
        elif args[:2] == ["secret", "set"]:
            code = 1 if self.set_fails else 0
        return subprocess.CompletedProcess(["gh", *args], code, stdout, "")

    def stores(self) -> list[tuple[list[str], str | None, str | None]]:
        return [call for call in self.calls if call[0][:2] == ["secret", "set"]]


def run(gh: FakeGh, answers: list[str], token: str = TOKEN) -> tuple[int, str]:
    out = io.StringIO()
    replies = iter(answers)
    with contextlib.redirect_stdout(out):
        code = wizard.run(REPO, lambda _: next(replies), lambda _: token, gh)
    return code, out.getvalue()


class TestTheWizard(unittest.TestCase):
    def test_the_token_goes_to_the_fork_on_stdin_and_never_into_an_argument(self):
        gh = FakeGh()
        code, out = run(gh, [])
        self.assertEqual(code, 0)
        [(args, stdin, token)] = gh.stores()
        self.assertEqual(args, ["secret", "set", wizard.NAME, "--repo", REPO])
        self.assertEqual((stdin, token), (TOKEN, None))
        self.assertFalse(any(TOKEN in " ".join(call[0]) for call in gh.calls))
        self.assertNotIn(TOKEN, out)

    def test_the_proof_runs_as_the_pasted_token(self):
        gh = FakeGh()
        run(gh, [])
        proofs = [call for call in gh.calls if call[0][:2] == ["api", f"/repos/{REPO}"]]
        self.assertEqual([call[2] for call in proofs], [TOKEN])

    def test_a_classic_token_is_refused(self):
        gh = FakeGh()
        code, _ = run(gh, [], token="ghp_CLASSICSECRET")
        self.assertEqual(code, 1)
        self.assertEqual(gh.stores(), [])

    def test_a_token_that_cannot_see_the_fork_is_refused(self):
        for seen in ("", "acme/other"):
            with self.subTest(seen=seen):
                gh = FakeGh(seen=seen)
                code, _ = run(gh, [])
                self.assertEqual(code, 1)
                self.assertEqual(gh.stores(), [])

    def test_a_stored_secret_is_kept_unless_the_operator_replaces_it(self):
        for answer, stores in (("", 0), ("n", 0), ("y", 1)):
            with self.subTest(answer=answer):
                gh = FakeGh(stored=f"OTHER\n{wizard.NAME}\n")
                code, _ = run(gh, [answer])
                self.assertEqual(code, 0)
                self.assertEqual(len(gh.stores()), stores)

    def test_it_stops_without_a_gh_login(self):
        gh = FakeGh(logged_in=False)
        self.assertEqual(run(gh, [])[0], 1)
        self.assertEqual(gh.stores(), [])

    def test_it_stops_on_a_repo_that_is_no_owner_and_name(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = wizard.run("not a repo", input, input, FakeGh())
        self.assertEqual(code, 1)

    def test_a_refused_store_fails(self):
        self.assertEqual(run(FakeGh(set_fails=True), [])[0], 1)

    def test_the_page_asks_for_the_fork_owner_and_the_permissions_the_push_needs(self):
        query = parse_qs(urlsplit(wizard.token_url(REPO)).query)
        self.assertEqual(query["target_name"], ["acme"])
        self.assertEqual(
            {key: query[key] for key in wizard.PERMISSIONS},
            {key: [value] for key, value in wizard.PERMISSIONS.items()},
        )
        self.assertLessEqual(len(query["name"][0]), 40)


if __name__ == "__main__":
    unittest.main()
