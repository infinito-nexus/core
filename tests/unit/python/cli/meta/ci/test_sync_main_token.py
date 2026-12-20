# covers: cli/meta/ci/sync_main_token.py
from __future__ import annotations

import contextlib
import getpass
import io
import subprocess
import unittest.mock
import warnings
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

from cli.meta.ci import sync_main_token as wizard

REPO = "acme/infinito-nexus-core"
TOKEN = "github_pat_11SECRETBODY"
CREATED = datetime(2026, 12, 13, 2, 58, tzinfo=UTC)


class FakeGh:
    def __init__(
        self, stored: str = "", seen_other: str = "", fails: tuple[str, ...] = ()
    ):
        """
        Args:
            stored: the secret names ``gh secret list`` prints.
            seen_other: the repository the token sees instead of the fork.
            fails: the ``gh`` calls, by their first two words, that exit 1.
        """
        self.stored = stored
        self.seen = seen_other or REPO
        self.fails = fails
        self.calls: list[tuple[list[str], str | None, str | None]] = []

    def __call__(self, args, stdin, token):
        self.calls.append((list(args), stdin, token))
        code = int(" ".join(args[:2]) in self.fails)
        stdout = ""
        if args[:2] == ["secret", "list"]:
            stdout = self.stored
        elif args[:2] == ["api", f"/repos/{REPO}"]:
            stdout = f"{self.seen}\n"
        return subprocess.CompletedProcess(["gh", *args], code, stdout, "")

    def stores(self) -> list[tuple[list[str], str | None, str | None]]:
        return [call for call in self.calls if call[0][:2] == ["secret", "set"]]


def run(gh: FakeGh, answers: list[str], token: str) -> tuple[int, str]:
    out = io.StringIO()
    replies = iter(answers)
    with contextlib.redirect_stdout(out):
        code = wizard.run(REPO, lambda _: next(replies), lambda _: token, gh)
    return code, out.getvalue()


class TestTheWizard(unittest.TestCase):
    def test_the_token_goes_to_the_fork_on_stdin_and_never_into_an_argument(self):
        gh = FakeGh()
        code, out = run(gh, [], TOKEN)
        self.assertEqual(code, 0)
        [(args, stdin, token)] = gh.stores()
        self.assertEqual(args, ["secret", "set", wizard.NAME, "--repo", REPO])
        self.assertEqual((stdin, token), (TOKEN, None))
        self.assertFalse(any(TOKEN in " ".join(call[0]) for call in gh.calls))
        self.assertNotIn(TOKEN, out)

    def test_the_proof_runs_as_the_pasted_token(self):
        gh = FakeGh()
        run(gh, [], TOKEN)
        proofs = [call for call in gh.calls if call[0][:2] == ["api", f"/repos/{REPO}"]]
        self.assertEqual([call[2] for call in proofs], [TOKEN])

    def test_a_classic_token_is_refused(self):
        gh = FakeGh()
        code, _ = run(gh, [], "ghp_CLASSICSECRET")
        self.assertEqual(code, 1)
        self.assertEqual(gh.stores(), [])

    def test_a_token_that_cannot_see_the_fork_is_refused(self):
        for gh in (
            FakeGh(fails=("api /repos/" + REPO,)),
            FakeGh(seen_other="acme/other"),
        ):
            with self.subTest(fails=gh.fails, seen=gh.seen):
                code, out = run(gh, [], TOKEN)
                self.assertEqual(code, 1)
                self.assertEqual(gh.stores(), [])
                self.assertIn("stays valid", out)

    def test_a_stored_secret_is_kept_unless_the_operator_replaces_it(self):
        for answer, stores in (("", 0), ("n", 0), ("y", 1)):
            with self.subTest(answer=answer):
                gh = FakeGh(stored=f"OTHER\n{wizard.NAME}\n")
                code, out = run(gh, [answer], TOKEN)
                self.assertEqual(code, 0)
                self.assertEqual(len(gh.stores()), stores)
                self.assertEqual("stays valid" in out, bool(stores))

    def test_it_stops_when_gh_cannot_list_the_secrets(self):
        gh = FakeGh(fails=("secret list",))
        code, out = run(gh, [], TOKEN)
        self.assertEqual(code, 1)
        self.assertEqual(gh.stores(), [])
        self.assertNotIn(wizard.TOKENS_PAGE, out)

    def test_it_stops_without_a_gh_login(self):
        gh = FakeGh(fails=("auth status",))
        self.assertEqual(run(gh, [], TOKEN)[0], 1)
        self.assertEqual(gh.stores(), [])

    def test_it_stops_without_gh_before_asking_anything(self):
        out = io.StringIO()
        with (
            unittest.mock.patch.object(wizard.shutil, "which", return_value=None),
            unittest.mock.patch.object(wizard, "run") as wizard_run,
            contextlib.redirect_stdout(out),
        ):
            code = wizard.main(["--repo", REPO])
        self.assertEqual(code, 1)
        wizard_run.assert_not_called()

    def test_it_stops_on_a_repo_that_is_no_owner_and_name(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = wizard.run("not a repo", input, input, FakeGh())
        self.assertEqual(code, 1)

    def test_a_refused_store_fails(self):
        self.assertEqual(run(FakeGh(fails=("secret set",)), [], TOKEN)[0], 1)

    def test_the_page_asks_for_the_fork_owner_and_the_permissions_the_push_needs(self):
        query = parse_qs(urlsplit(wizard.token_url(REPO, CREATED)).query)
        self.assertEqual(query["target_name"], ["acme"])
        self.assertEqual(
            {key: query[key] for key in wizard.PERMISSIONS},
            {key: [value] for key, value in wizard.PERMISSIONS.items()},
        )
        self.assertLessEqual(len(query["name"][0]), 40)

    def test_a_rerun_a_second_later_names_a_new_token(self):
        names = {
            parse_qs(urlsplit(wizard.token_url(REPO, created)).query)["name"][0]
            for created in (CREATED, CREATED + timedelta(seconds=1))
        }
        self.assertEqual(len(names), 2)

    def test_without_a_terminal_the_token_is_never_read(self):
        read: list[str] = []

        def fallback(prompt: str) -> str:
            warnings.warn("echo", getpass.GetPassWarning, stacklevel=2)
            read.append(prompt)
            return TOKEN

        gh = FakeGh()
        with (
            unittest.mock.patch.object(wizard.getpass, "getpass", fallback),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            code = wizard.run(REPO, input, wizard.ask_hidden, gh)
        self.assertEqual((code, read, gh.stores()), (1, [], []))


class TestGh(unittest.TestCase):
    def test_every_call_targets_github_com_whatever_host_is_inherited(self):
        for token in (None, TOKEN):
            with (
                self.subTest(token=token is not None),
                unittest.mock.patch.dict(
                    wizard.os.environ, {"GH_HOST": "ghe.example.com"}, clear=True
                ),
                unittest.mock.patch.object(wizard.subprocess, "run") as gh_run,
            ):
                wizard.run_gh(["auth", "status"], None, token)
                env = gh_run.call_args.kwargs["env"]
                self.assertEqual(
                    (env["GH_HOST"], env.get("GH_TOKEN")), ("github.com", token)
                )


if __name__ == "__main__":
    unittest.main()
