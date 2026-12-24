# covers: utils/github/role_proof/deploy_log.py roles/test-e2e-cli/tasks/run_one.yml roles/test-e2e-playwright/tasks/01_setup/orchestrate.yml
from __future__ import annotations

import unittest

from utils.github.role_proof.deploy_log import UNMARKED_ROUND, read_log
from utils.github.role_proof.model import (
    FAILED,
    INITIAL,
    PARTIAL,
    PASSED,
    SKIPPED,
    UNMARKED,
    UNREADABLE,
    UPDATE,
)

from ._samples import cli_answer, cli_log, cli_task, tasks

SEGMENT = "matrix-deploy: round 2/3 inv=/tmp/i variants={{}} apps=[] PASS {0} ({1})\n"
FIRST = SEGMENT.format(1, INITIAL)
SECOND = SEGMENT.format(2, UPDATE)
MARIADB = "svc-db-mariadb"


def read(text):
    return read_log(text.splitlines(keepends=True))


class TestCommandLineTests(unittest.TestCase):
    def only(self, text):
        ((run,),) = read(text).cli.values()
        return run

    def result(self, rc, stdout):
        run = self.only(cli_log(MARIADB, rc, stdout))
        return run.result, run.skips

    def test_the_exit_code_decides_without_a_skip(self):
        self.assertEqual(self.result(0, "all good"), (PASSED, ()))
        self.assertEqual(self.result(1, "gone"), (FAILED, ()))

    def test_a_test_that_prints_nothing_but_skip_did_not_pass(self):
        self.assertEqual(self.result(0, "⏭️ SKIPPED: none"), (SKIPPED, ("SKIP none",)))

    def test_a_skip_between_other_lines_passes_in_part(self):
        self.assertEqual(
            self.result(0, "read ok\nSKIP: no write"), (PARTIAL, ("SKIP no write",))
        )

    def test_a_secret_never_reaches_the_result_file(self):
        _, skips = self.result(0, "SKIP: login with hunter2secret refused")
        self.assertEqual(skips, ("SKIP login with ... refused",))

    def test_an_answer_that_says_not_how_the_test_ended_is_unreadable(self):
        whole = cli_answer(0, "good")
        cases = {
            "no exit code": whole.replace("rc: 0", "changed: false"),
            "an exit code that is text": whole.replace("rc: 0", "rc: gone"),
            "no output": whole.replace("stdout:", "censored:"),
            "broken YAML": whole.replace("rc: 0", "rc: [0"),
            "nothing, as in a swarm row": "ok: [web-app-gitea-swarm-mgr-01]\n",
        }
        for name, answer in cases.items():
            with self.subTest(name):
                run = self.only(cli_task(MARIADB) + answer)
                self.assertEqual((run.result, run.skips), (UNREADABLE, ()))

    def test_every_pass_and_every_host_counts_on_its_own(self):
        text = (
            FIRST
            + cli_log(MARIADB, 0, "good")
            + SECOND
            + cli_log(MARIADB, 0, "SKIP: once")
            + cli_answer(1, "bad").replace("localhost", "n2")
        )
        self.assertEqual(
            [(r.round, r.deploy_pass, r.result) for r in read(text).cli[MARIADB]],
            [(2, INITIAL, PASSED), (2, UPDATE, SKIPPED), (2, UPDATE, FAILED)],
        )

    def test_a_pass_no_deploy_has_marks_nothing(self):
        run = self.only(SEGMENT.format(1, "evil") + cli_log(MARIADB, 0, "good"))
        self.assertEqual((run.round, run.deploy_pass), (UNMARKED_ROUND, UNMARKED))

    def test_the_result_of_the_next_task_belongs_to_no_test(self):
        text = (
            cli_task(MARIADB)
            + "TASK [test-e2e-cli : 🧹 Drop the staged files] ****\n"
            + cli_answer(0, "gone")
        )
        self.assertEqual(read(text).cli, {})

    def test_a_task_header_inside_a_line_starts_no_task(self):
        text = "the app says " + cli_task("web-app-gitea") + cli_answer(0, "good")
        self.assertEqual(read(text).cli, {})


class TestBrowserRetry(unittest.TestCase):
    def test_only_the_repeated_role_of_that_pass_is_named(self):
        included = (
            "included: /opt/src/infinito/roles/test-e2e-playwright/tasks/02_run_one.yml"
            " for localhost => (item={0})\n"
        )
        (label,) = (
            task["loop_control"]["label"]
            for task in tasks(
                "roles/test-e2e-playwright/tasks/01_setup/orchestrate.yml"
            )
            if task.get("vars", {}).get("_playwright_retry")
        )
        repeated = label.replace("{{ playwright_role_id }}", "web-app-gitea")
        text = SECOND + included.format("web-app-taiga") + included.format(repeated)
        self.assertEqual(read(text).retried, {("web-app-gitea", UPDATE)})


if __name__ == "__main__":
    unittest.main()
