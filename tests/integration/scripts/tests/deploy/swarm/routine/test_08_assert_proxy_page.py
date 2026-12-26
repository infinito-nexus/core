# covers: roles/web-app-mediawiki/meta/variants.yml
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
CODE = "var u='//matomo.test/';g.src=u+'matomo.js';"
SCRIPT = f'<script data-matomo-site-id="3">{CODE}</script>'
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

    def test_a_script_inside_the_head_passes(self) -> None:
        neighbours = (
            "<meta name=\"a\" content='1 > 0'>\n<!--infinito-inj-->"
            '<link rel="stylesheet" href="/a.css"><style>a > b {}</style>'
            "<noscript><img src='/a.png'></noscript><script>if (1 < 2) {}</script>"
        )
        for head in (SCRIPT, neighbours + SCRIPT):
            with self.subTest(head):
                html = page(head, TEXT)
                rc, output, _ = check(STUB_PAGE=html, STUB_LAST_PAGE=html)
                self.assertEqual(rc, 0, output)
                self.assertIn(PASSED, output)

    def test_the_manager_asks_the_proxy_address_once_per_replica(self) -> None:
        _, output, calls = check()
        request = (
            "exec -i lab-mgr curl -fksS --compressed --max-time 60 "
            "--connect-to ::192.0.2.10: -H @- http://wiki.test/index.php/Swarm_drill"
        )
        self.assertEqual([call for call in calls if " curl " in call], [request] * 3)
        self.assertNotIn("wikiToken", "\n".join([output, *calls]))

    def test_every_run_writes_a_text_of_its_own(self) -> None:
        self.assertNotEqual(check()[2], check()[2])

    def test_a_page_whose_head_lacks_the_script_fails(self) -> None:
        cases = {
            "no script": page("", TEXT),
            "after the head": page("", TEXT).replace("</head>", f"</head>{SCRIPT}"),
            "in the body": page("", SCRIPT + TEXT),
            "in a comment": page(f"<!--{SCRIPT}-->", TEXT),
            "in a template": page(f"<template>{SCRIPT}</template>", TEXT),
            "in a noscript": page(f"<noscript>{SCRIPT}</noscript>", TEXT),
            "after an element that ends the head": page(f"<br>{SCRIPT}", TEXT),
            "after an element named like a link": page(f"<link-x>{SCRIPT}", TEXT),
            "after text that ends the head": page(f"Warning{SCRIPT}", TEXT),
            "after a warning ahead of the page": f"<b>Warning</b>{page(SCRIPT, TEXT)}",
            "in the body of a head left open": page("", SCRIPT + TEXT).replace(
                "</head>", ""
            ),
            "in a page without a head": (
                f"<!DOCTYPE html><html><body>{SCRIPT}{TEXT}</body></html>"
            ),
            "without a site id": page(SCRIPT.replace('"3"', '""'), TEXT),
            "with the site id 0": page(SCRIPT.replace('"3"', '"0"'), TEXT),
            "with an unrendered site id": page(SCRIPT.replace("3", "{{ id }}"), TEXT),
            "without the tracker": page(SCRIPT.replace("matomo.js", "gone.js"), TEXT),
            "that a browser does not run": page(
                SCRIPT.replace("<script", '<script type="text/plain"'), TEXT
            ),
            "of another feature": page(f"<script>{CODE}</script>", TEXT),
        }
        for name, html in cases.items():
            with self.subTest(name):
                self.assert_red(NO_SCRIPT, STUB_PAGE=html)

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

    def test_the_whole_matrix_checks_the_variant_deployed_last(self) -> None:
        for variant in ("", ","):
            with self.subTest(variant=variant):
                rc, output, _ = check(variant=variant)
                self.assertEqual(rc, 0, output)
                self.assertIn(PASSED, output)


if __name__ == "__main__":
    unittest.main()
