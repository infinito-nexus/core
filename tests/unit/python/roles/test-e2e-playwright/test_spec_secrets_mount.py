from __future__ import annotations

import copy
import re
import unittest
from itertools import pairwise

from . import role_task
from ._spec_secrets_mount_checks import (
    LAYOUT_MUTATIONS,
    MASKER_TAIL,
    MOUNT_CONDITION,
    OWN_COMMAND,
    STAGED_REPORTS,
    parallel_mutated,
    parallel_violations,
    queue_violations,
    serial_pass,
    serial_violations,
)
from ._spec_secrets_wiring import (
    QUEUE_TASKS,
    SECRETS_DIR,
    SECRETS_TASKS,
    STALE_DIR,
    TEMPLATE_EXISTS,
    env_task,
    job_violations,
    layout_violations,
    mount_violations,
    render_argv,
    role_tasks,
    run_argv,
)


class TestSpecSecretsMount(unittest.TestCase):
    def test_only_a_role_with_the_template_gets_the_mount_and_the_switch(self) -> None:
        self.assertEqual(mount_violations(run_argv()), [])
        queued = role_task("03_run_pass.yml", "📬")["vars"]["_playwright_argv"]
        self.assertEqual(queued, run_argv())

    def test_every_run_disables_core_dumps_in_the_container(self) -> None:
        for exists, directory in ((False, STALE_DIR), (True, SECRETS_DIR)):
            with self.subTest(template=exists):
                argv = render_argv(run_argv(), exists, directory)
                self.assertIn(
                    ("--shm-size=1g", "--ulimit=core=0"), list(pairwise(argv))
                )

    def test_the_role_level_env_file_is_untouched(self) -> None:
        self.assertEqual(env_task()["ansible.builtin.copy"]["mode"], "0644")
        self.assertNotIn("secrets", str(env_task()))

    def test_the_secrets_reach_the_run_directory_and_no_task_prints_one(self) -> None:
        self.assertEqual(layout_violations(role_tasks(SECRETS_TASKS)), [])

    def test_the_serial_pass_settles_removes_fails_and_then_archives(self) -> None:
        self.assertEqual(serial_violations(role_tasks("03_run_pass.yml")), [])

    def test_the_parallel_run_archives_only_masked_reports(self) -> None:
        problems = parallel_violations(
            role_tasks("01_setup/parallel.yml"), role_tasks("01_setup/orchestrate.yml")
        )
        self.assertEqual(problems, [])

    def test_a_job_left_to_the_serial_runner_creates_no_directory(self) -> None:
        self.assertEqual(queue_violations(role_tasks(QUEUE_TASKS)), [])

    def test_a_queued_job_keeps_the_masker_and_its_flags(self) -> None:
        content = role_task(QUEUE_TASKS, "📮")["ansible.builtin.copy"]["content"]
        self.assertEqual(job_violations(content), [])


class TestSpecSecretsMountNegativeControls(unittest.TestCase):
    def test_a_mount_without_the_template_condition_or_as_a_volume_is_caught(
        self,
    ) -> None:
        argv = " ".join(run_argv().split())
        for old, new in (
            (MOUNT_CONDITION, "'/.cid'] if true else [])"),
            (STAGED_REPORTS, "_playwright_pass_reports_dir"),
            (
                (
                    "'--mount', 'type=bind,src=' ~ _playwright_spec_secrets_path ~ "
                    "',dst=/run/spec-secrets,readonly'"
                ),
                "'-v', _playwright_spec_secrets_path ~ ':/run/spec-secrets:ro'",
            ),
            ("'--log-driver=none', ", ""),
        ):
            with self.subTest(old=old):
                self.assertEqual(argv.count(old), 1)
                self.assertNotEqual(mount_violations(argv.replace(old, new)), [])

    def test_a_secrets_run_that_renders_its_own_command_is_caught(self) -> None:
        self.assertEqual(run_argv().count(MASKER_TAIL), 1)
        rendered = run_argv().replace(MASKER_TAIL, OWN_COMMAND)
        self.assertIn(
            "a run with the template renders a command, not the masker",
            mount_violations(rendered),
        )

    def test_a_dropped_reset_salt_diff_temp_or_scrub_entry_is_caught(self) -> None:
        for mutation, mutate in LAYOUT_MUTATIONS.items():
            with self.subTest(mutation=mutation):
                tasks = copy.deepcopy(role_tasks(SECRETS_TASKS))
                mutate(tasks)
                self.assertNotEqual(layout_violations(tasks), [])

    def test_a_serial_cleanup_that_skips_hides_or_archives_too_early_is_caught(
        self,
    ) -> None:
        for mutation, message in (
            ("drop", "the serial run removes no secrets in its always section"),
            ("reverse", "the serial run does not mask, remove and then fail"),
            ("strict", "a failed serial masking skips the removal"),
            ("silent", "a failed serial masking does not fail the pass"),
            ("early", "the serial run archives its reports before they are masked"),
            (
                "stage",
                "the serial scrub does not remove the container and mask the reports",
            ),
        ):
            with self.subTest(mutation=mutation):
                run_pass = copy.deepcopy(role_tasks("03_run_pass.yml"))
                outer, serial = serial_pass(run_pass)
                block = serial["always"][0]["block"]
                if mutation == "drop":
                    serial.pop("always")
                elif mutation == "reverse":
                    block.reverse()
                elif mutation == "strict":
                    block[0].pop("ignore_errors")
                elif mutation == "silent":
                    block[2]["when"] = "false"
                elif mutation == "early":
                    serial["block"].append(outer["block"].pop(1))
                else:
                    block[0]["ansible.builtin.command"]["argv"].insert(
                        4, "{{ _playwright_stage_dir }}"
                    )
                self.assertIn(message, serial_violations(run_pass))

    def test_a_parallel_cleanup_that_skips_hides_or_ships_a_failure_is_caught(
        self,
    ) -> None:
        for mutation, message in (
            ("drop", "the parallel run removes no secrets after its containers"),
            ("late", "the parallel run does not mask its files after its containers"),
            ("strict", "a failed masking skips the parallel run's removal and reports"),
            ("sweep", "a failed removal skips the parallel run's reports"),
            ("silent", "a parallel run with ['scrubs'] failed does not fail"),
            ("archive", "a parallel run with ['scrubs'] failed archives [True, True]"),
            ("prune", "a run does not start by removing a killed run's secrets"),
            ("early", "a run does not start by removing a killed run's secrets"),
            ("unisolated", "a run does not start by removing a killed run's secrets"),
            ("unguarded", "the prune reports changed [True, False, 'undefined']"),
        ):
            with self.subTest(mutation=mutation):
                self.assertIn(message, parallel_mutated(mutation))

    def test_a_job_that_creates_a_directory_for_a_serial_fallback_is_caught(
        self,
    ) -> None:
        queued = copy.deepcopy(role_tasks(QUEUE_TASKS))
        queued[0]["when"] = TEMPLATE_EXISTS
        self.assertEqual(
            queue_violations(queued),
            ["a probe of {'rc': 1} creates True without its job"],
        )

    def test_a_job_that_puts_its_flags_into_the_masker_is_caught(self) -> None:
        content = role_task(QUEUE_TASKS, "📮")["ansible.builtin.copy"]["content"]
        broken = re.sub(
            r"_playwright_argv\[:\(.*?\) \+ 1\]", "_playwright_argv[:2]", content
        )
        self.assertNotEqual(broken, content)
        self.assertEqual(
            job_violations(broken), ["the job argv is wrong with template=True"]
        )


if __name__ == "__main__":
    unittest.main()
