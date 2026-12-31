from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

STEP = (
    PROJECT_ROOT
    / "scripts"
    / "tests"
    / "deploy"
    / "swarm"
    / "routine"
    / "08_assert_proxy_page.sh"
)
DOCKER_STUB = Path(__file__).parent / "fixtures" / "proxy_page_docker.sh"
TEXT = "@TEXT@"
SCRIPT = '<script data-matomo-site-id="3">g.src=u+"matomo.js";</script>'
PASSED = "==> proxy page check passed"
NO_SCRIPT = "holds no Matomo script with a site id inside its head element"
SKIP = "SKIP: proxy page check"


def page(head: str, body: str) -> str:
    return (
        f"<!DOCTYPE html><html><head><title>Swarm drill</title>{head}</head>"
        f"<body>{body}</body></html>"
    )


GREEN_RUN = {
    "BASH_ENV": "",
    "APP_ID": "web-app-mediawiki",
    "variant": "0",
    "disable": "",
    "MGR": "lab-mgr",
    "MGR_IP": "192.0.2.10",
    "WRK1": "lab-wrk-1",
    "WRK2": "lab-wrk-2",
    "INITIAL_NODE": "lab-wrk-1",
    "NEW_NODE": "lab-wrk-2",
    "RESCHED_TIMEOUT": "3",
    "SWARM_DRILL_ENV": "",
    "STUB_SERVICES": "mediawiki_mediawiki",
    "STUB_LEFT": "Shutdown 5 seconds ago",
    "STUB_REPLICAS": "3/3",
    "STUB_CONTAINER": "0123456789ab",
    "STUB_READER": "Server: http://wiki.test\nCookie: wikiUserID=7; wikiToken=stub",
    "STUB_PROXY": "ok",
    "STUB_PAGE": page(SCRIPT, TEXT),
    "STUB_LAST_PAGE": page(SCRIPT, TEXT),
}


def check(**changed: str | None) -> tuple[int, str, list[str]]:
    """
    Args:
        changed: the variables that differ from ``GREEN_RUN``, None for one the
            run does not set. ``@TEXT@`` in a page becomes the text the step
            wrote, and ``STUB_LAST_PAGE`` answers the last request.

    Returns:
        The exit code, the whole output, and the docker calls in order with the
        text the step wrote into the page.
    """
    with tempfile.TemporaryDirectory() as tmp:
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir()
        (bin_dir / "docker").symlink_to(DOCKER_STUB)
        (bin_dir / "sleep").symlink_to("/bin/true")
        log = Path(tmp) / "calls.log"
        log.touch()
        run = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(log),
            **GREEN_RUN,
            **changed,
        }
        done = subprocess.run(
            ["bash", str(STEP)],
            cwd=PROJECT_ROOT,
            env={name: value for name, value in run.items() if value is not None},
            capture_output=True,
            text=True,
            check=False,
        )
        calls = log.read_text().splitlines()  # nocheck: cache-read  stub call log
        return done.returncode, done.stdout + done.stderr, calls


class TestProxyPage(unittest.TestCase):
    def assert_red(self, reason: str, **changed: str | None) -> None:
        rc, output, _ = check(**changed)
        self.assertNotEqual(rc, 0, output)
        self.assertIn(reason, output)
        self.assertNotIn(PASSED, output)

    def test_the_manager_asks_the_proxy_address_once_per_replica(self) -> None:
        rc, output, calls = check()
        self.assertEqual(rc, 0, output)
        self.assertIn(PASSED, output)
        request = (
            "exec -i lab-mgr curl -fksS --compressed --max-time 60 "
            "--connect-to ::192.0.2.10: -H @- http://wiki.test/index.php/Swarm_drill"
        )
        self.assertEqual([call for call in calls if " curl " in call], [request] * 3)
        self.assertNotIn("wikiToken", "\n".join([output, *calls]))

    def test_every_run_writes_a_text_of_its_own(self) -> None:
        self.assertNotEqual(check()[2], check()[2])

    def test_one_replica_whose_page_lacks_the_script_fails(self) -> None:
        self.assert_red(NO_SCRIPT, STUB_LAST_PAGE=page("", TEXT))

    def test_an_answer_that_is_not_the_wiki_page_fails(self) -> None:
        self.assert_red(
            "without the text the drill wrote", STUB_PAGE=page(SCRIPT, "login")
        )

    def test_a_proxy_that_does_not_serve_the_page_fails(self) -> None:
        self.assert_red("the proxy did not serve", STUB_PROXY="down")

    def test_a_wiki_that_names_no_server_is_not_blamed_on_the_proxy(self) -> None:
        self.assert_red("the wiki named no server address", STUB_READER="Error")

    def test_an_app_that_has_not_moved_fails(self) -> None:
        for left in (GREEN_RUN["STUB_LEFT"] + "\nRunning 2 minutes ago", "Running"):
            with self.subTest(left):
                self.assert_red("did not leave lab-wrk-1", STUB_LEFT=left)
        for replicas in ("2/3", "0/0", "1/11"):
            with self.subTest(replicas):
                self.assert_red("did not leave lab-wrk-1", STUB_REPLICAS=replicas)
        self.assert_red("cannot locate", STUB_CONTAINER="")

    def test_an_unanswered_question_is_no_answer(self) -> None:
        self.assert_red("STUB_LEFT", STUB_LEFT=None)
        self.assert_red("out of range", variant="9")

    def test_a_missing_handover_fails(self) -> None:
        self.assert_red("INITIAL_NODE is required", INITIAL_NODE=None)
        self.assert_red("NEW_NODE is required", NEW_NODE=None)

    def test_the_check_does_not_open_the_token_store_of_the_host(self) -> None:
        with tempfile.TemporaryDirectory() as state:
            (Path(state) / "secrets" / "tokens.yml").mkdir(parents=True)
            rc, output, _ = check(INFINITO_DIR_VAR_LIB=state)
        self.assertEqual(rc, 0, output)
        self.assertIn(PASSED, output)

    def test_a_policy_the_proxy_left_in_the_page_fails(self) -> None:
        policy = '<meta http-equiv="Content-Security-Policy" content="default-src">'
        self.assert_red(
            "content security policy", STUB_PAGE=page(SCRIPT + policy, TEXT)
        )

    def test_every_run_without_a_wiki_tracked_by_matomo_says_so(self) -> None:
        cases = {
            "another app": {"APP_ID": "web-app-n8n"},
            "no matomo": {"variant": "2"},
            "matomo for other apps only": {"variant": "3"},
            "matomo in an earlier round only": {"variant": "0,1"},
            "matomo disabled for the run": {"disable": "matomo"},
        }
        for name, case in cases.items():
            with self.subTest(name):
                rc, output, calls = check(**case)
                self.assertEqual([rc, calls], [0, []], output)
                self.assertIn(SKIP, output)
                self.assertNotIn(PASSED, output)

    def test_a_job_that_ends_with_the_stack_torn_down_skips_the_check(self) -> None:
        for services in ("", "mediawiki_database"):
            with self.subTest(services):
                rc, output, calls = check(
                    STUB_SERVICES=services, INITIAL_NODE=None, NEW_NODE=None
                )
                self.assertEqual([rc, len(calls)], [0, 1], output)
                self.assertIn(SKIP, output)
                self.assertNotIn(PASSED, output)
        self.assert_red("did not leave lab-wrk-1", STUB_REPLICAS="")
        self.assert_red("STUB_SERVICES", STUB_SERVICES=None, INITIAL_NODE=None)

    def test_the_whole_matrix_checks_the_variant_deployed_last(self) -> None:
        for variant in ("", ","):
            with self.subTest(variant=variant):
                rc, output, _ = check(variant=variant)
                self.assertEqual(rc, 0, output)
                self.assertIn(PASSED, output)


if __name__ == "__main__":
    unittest.main()
