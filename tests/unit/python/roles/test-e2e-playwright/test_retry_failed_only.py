from __future__ import annotations

import base64
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from utils.cache.files import read_text

from . import role_task
from ._spec_secrets_wiring import (
    ARGV_VARS,
    PATH_FACT,
    PLAIN_TAIL,
    REPORTS_DIR,
    SECRETS_DIR,
    STAGE_DIR,
    environment,
    holds,
    render,
    role_tasks,
    role_vars,
    run_argv,
)
from .test_spec_secrets_capture import CONFIG, node

RECORD_FILE = role_vars()["TEST_E2E_PLAYWRIGHT_LAST_FAILED_FILE"]
RETRY_ARGUMENTS = [
    environment()
    .from_string(word)
    .render(TEST_E2E_PLAYWRIGHT_LAST_FAILED_FILE=RECORD_FILE)
    for word in role_vars()["TEST_E2E_PLAYWRIGHT_RETRY_ARGUMENTS"]
]
STAGED = {"changed": True, "dest": f"{STAGE_DIR}/{RECORD_FILE}"}
SKIPPED = {"changed": False, "skipped": True}
NARROW = "🔁 Narrow the retry"
RESET = "🧽 Forget the record"
PARSE = "🧩 Parse the record"
STAGE = "📋 Stage them"
SHOW = "💬 Show whether the retry"
CLEAR = "🧹 Remove the outputs"
RETRY_INCLUDE = "🔁 Retry failed roles"
FIXTURES = Path(__file__).parent / "fixtures"
SET_FACT = "ansible.builtin.set_fact"


def record_file() -> str:
    """Load ``playwright.config.js`` with a stub ``@playwright/test``.

    Returns:
        The ``outputFile`` its last-failed reporter writes, empty without one.
    """
    with tempfile.TemporaryDirectory() as tmp:
        stub = Path(tmp) / "node_modules" / "@playwright" / "test"
        stub.mkdir(parents=True)
        shutil.copyfile(FIXTURES / "playwright_test_stub.js", stub / "index.js")
        config = Path(tmp) / CONFIG.name
        config.write_text(read_text(str(CONFIG)))
        timeouts = {
            f"PLAYWRIGHT_{name}_TIMEOUT": "1"
            for name in ("TEST", "EXPECT", "NAVIGATION", "ACTION")
        }
        return node(
            read_text(str(FIXTURES / "show_record_file.js")), str(config), **timeouts
        )


def slurped(record: Any) -> dict:
    """Return what ``slurp`` registers for a record file.

    Args:
        record: the record's JSON value, a ``str`` for the file's raw text,
            None for a missing file.
    """
    if record is None:
        return {"failed": True, "msg": "file not found"}
    text = record if isinstance(record, str) else json.dumps(record)
    return {"content": base64.b64encode(text.encode()).decode()}


def set_facts(tasks: list[dict], facts: dict, variables: dict) -> dict:
    """Apply ``set_fact`` tasks in order, each task's ``vars`` in scope.

    Args:
        tasks: the parsed ``set_fact`` tasks.
        facts: the facts before the first task.
        variables: the other variables in scope.

    Returns:
        The facts after the last task.
    """
    for task in tasks:
        scope = {**variables, **facts}
        scope.update({k: render(v, **scope) for k, v in task.get("vars", {}).items()})
        facts = {
            **facts,
            **{
                k: render(v, **scope) if isinstance(v, str) else v
                for k, v in task[SET_FACT].items()
            },
        }
    return facts


def parsed(variables: dict, block: dict | None = None) -> dict:
    """Run the reset and the parse block of the narrowing on a slurped record.

    Args:
        variables: the variables in scope, ``_playwright_last_failed`` included.
        block: the parse block, the role's own when None.

    Returns:
        The facts the reset and the parse block leave.
    """
    facts = set_facts([role_task("03_run_pass.yml", RESET)], {}, variables)
    block = block or role_task("03_run_pass.yml", PARSE)
    if not holds(block["when"], **variables):
        return facts
    try:
        return set_facts(block["block"], facts, variables)
    except ValueError:
        if not block.get("rescue"):
            raise
        return set_facts(block["rescue"], facts, variables)


def pass_vars(record: Any, secrets: bool = False) -> dict:
    """Return the variables the staging task of a retry sees.

    Args:
        record: the first attempt's record as ``slurped`` takes it.
        secrets: whether the role ships a spec secrets template.
    """
    variables = {
        "_playwright_last_failed": slurped(record),
        "_playwright_secrets_template_stat": {"stat": {"exists": secrets}},
        "_playwright_stage_dir": STAGE_DIR,
        "_playwright_pass_reports_dir": REPORTS_DIR,
        "application_id": "web-app-x",
        "TEST_E2E_PLAYWRIGHT_LAST_FAILED_FILE": RECORD_FILE,
    }
    return {**variables, **parsed(variables)}


def command_tail(staged: dict | None, argv: str | None = None) -> list:
    """Render what the plain run's container executes after the image.

    Args:
        staged: the registered result of the staging task, None for none.
        argv: the argv expression, the run task's own when None.
    """
    facts = {
        **ARGV_VARS,
        "TEST_E2E_PLAYWRIGHT_RETRY_ARGUMENTS": RETRY_ARGUMENTS,
        "TEST_E2E_PLAYWRIGHT_MASK_ARGV": [],
        "_playwright_secrets_template_stat": {"stat": {"exists": False}},
        PATH_FACT: SECRETS_DIR,
    }
    if staged is not None:
        facts["_playwright_last_failed_staged"] = staged
    rendered = render(argv or run_argv(), **facts)
    return rendered[rendered.index(ARGV_VARS["TEST_E2E_PLAYWRIGHT_IMAGE"]) + 1 :]


class TestRetryRerunsOnlyTheUnfinishedTests(unittest.TestCase):
    def test_a_staged_record_narrows_the_run_to_last_failed(self) -> None:
        self.assertEqual(
            command_tail(STAGED),
            [*PLAIN_TAIL[:2], " ".join([PLAIN_TAIL[2], *RETRY_ARGUMENTS])],
        )

    def test_the_retry_reads_the_file_the_staging_writes_through_the_stage_mount(
        self,
    ) -> None:
        dest = (
            environment()
            .from_string(
                role_task("03_run_pass.yml", STAGE)["ansible.builtin.copy"]["dest"]
            )
            .render(**pass_vars(None))
        )
        mounted = render(
            run_argv(),
            **ARGV_VARS,
            TEST_E2E_PLAYWRIGHT_MASK_ARGV=[],
            _playwright_secrets_template_stat={"stat": {"exists": False}},
            **{PATH_FACT: SECRETS_DIR},
        )
        host, container = next(
            item.split(":")[:2] for item in mounted if str(item).endswith(":/e2e")
        )
        read = next(
            word.split("=", 1)[1]
            for word in RETRY_ARGUMENTS
            if word.startswith("--last-failed-file=")
        )
        self.assertEqual(read, dest.replace(host, container, 1))

    def test_a_first_attempt_or_a_retry_without_a_record_runs_the_whole_suite(
        self,
    ) -> None:
        for staged in (None, SKIPPED):
            with self.subTest(staged=staged):
                self.assertEqual(command_tail(staged), PLAIN_TAIL)

    def test_only_a_usable_record_of_a_role_without_spec_secrets_is_staged(
        self,
    ) -> None:
        when = role_task("03_run_pass.yml", STAGE)["when"]
        record = {"status": "failed", "failedTests": ["a1b2-c3d4"]}
        for case, variables, expected in (
            ("failed tests recorded", pass_vars(record), True),
            ("no record: crashed before results", pass_vars(None), False),
            (
                "record lists no test",
                pass_vars({"status": "failed", "failedTests": []}),
                False,
            ),
            ("record without the key", pass_vars({"status": "interrupted"}), False),
            ("failed tests no list", pass_vars({"failedTests": "a1b2-c3d4"}), False),
            ("empty record file", pass_vars(""), False),
            ("record not JSON", pass_vars('{"failedTests": ['), False),
            ("spec secrets run", pass_vars(record, secrets=True), False),
        ):
            with self.subTest(case=case):
                self.assertEqual(holds(when, **variables), expected)

    def test_an_unreadable_record_is_marked_and_lists_no_test(self) -> None:
        for case, record, tests, unreadable in (
            ("failed tests recorded", {"failedTests": ["a1b2"]}, ["a1b2"], False),
            ("no record", None, [], False),
            ("failed tests no list", {"failedTests": {"a1b2": 1}}, [], False),
            ("record no object", ["a1b2"], [], False),
            ("record without the key", {"status": "interrupted"}, [], False),
            ("empty record file", "", [], True),
            ("record not JSON", "{", [], True),
        ):
            with self.subTest(case=case):
                facts = pass_vars(record)
                self.assertEqual(
                    (
                        facts["_playwright_last_failed_tests"],
                        facts["_playwright_last_failed_unreadable"],
                    ),
                    (tests, unreadable),
                )

    def test_the_reset_clears_every_fact_the_parse_sets_before_it_runs(self) -> None:
        narrow = role_task("03_run_pass.yml", NARROW)["block"]
        names = [task["name"] for task in narrow]
        reset = next(i for i, name in enumerate(names) if name.startswith(RESET))
        parse = next(i for i, name in enumerate(names) if name.startswith(PARSE))
        self.assertLess(reset, parse)
        self.assertNotIn("when", narrow[reset])
        set_by_parse = {
            fact
            for task in narrow[parse]["block"] + narrow[parse]["rescue"]
            for fact in task[SET_FACT]
        }
        self.assertLessEqual(set_by_parse, set(narrow[reset][SET_FACT]))

    def test_the_message_renders_for_every_outcome_and_tells_them_apart(self) -> None:
        msg = role_task("03_run_pass.yml", SHOW)["ansible.builtin.debug"]["msg"]
        record = {"status": "failed", "failedTests": ["a", "b", "c"]}
        env = environment()
        by_reason: dict[str, set[str]] = {}
        for reason, found, secrets, staged in (
            ("narrowed", record, False, STAGED),
            ("crashed", None, False, SKIPPED),
            ("empty", {"failedTests": []}, False, SKIPPED),
            ("empty", {"failedTests": "a"}, False, SKIPPED),
            ("unreadable", "", False, SKIPPED),
            ("unreadable", "{", False, SKIPPED),
            ("secrets", record, True, SKIPPED),
        ):
            by_reason.setdefault(reason, set()).add(
                env.from_string(msg).render(
                    **pass_vars(found, secrets=secrets),
                    _playwright_last_failed_staged=staged,
                )
            )
        self.assertEqual([len(m) for m in by_reason.values()], [1] * len(by_reason))
        self.assertEqual(len(set().union(*by_reason.values())), len(by_reason))

    def test_only_the_retry_include_enables_the_narrowing(self) -> None:
        when = role_task("03_run_pass.yml", NARROW)["when"]
        includes = [
            task
            for task in role_tasks("01_setup/orchestrate.yml")
            if task.get("ansible.builtin.include_tasks") == "02_run_one.yml"
        ]
        enabled = {
            task["name"]: holds(
                when, **{k: v for k, v in task["vars"].items() if k != "application_id"}
            )
            for task in includes
        }
        self.assertEqual(
            [name for name, on in enabled.items() if on],
            [next(n for n in enabled if n.startswith(RETRY_INCLUDE))],
        )

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_config_writes_the_record_where_the_retry_reads_it(self) -> None:
        mounted = render(
            run_argv(),
            **ARGV_VARS,
            TEST_E2E_PLAYWRIGHT_MASK_ARGV=[],
            _playwright_secrets_template_stat={"stat": {"exists": False}},
            **{PATH_FACT: SECRETS_DIR},
        )
        host, container = next(
            item.split(":")[:2] for item in mounted if str(item).endswith(":/reports")
        )
        written = record_file()
        slurp = role_task("03_run_pass.yml", "📖 Read the tests")
        read = (
            environment()
            .from_string(slurp["ansible.builtin.slurp"]["src"])
            .render(**pass_vars(None))
        )
        self.assertEqual(written.replace(container, host, 1), read)

    def test_the_retry_reads_the_record_before_every_pass_removes_it(self) -> None:
        tasks = role_tasks("03_run_pass.yml")
        names = [task["name"] for task in tasks]
        narrow = next(i for i, name in enumerate(names) if name.startswith(NARROW))
        clear = next(i for i, name in enumerate(names) if name.startswith(CLEAR))
        self.assertLess(narrow, clear)
        removed = (
            environment(native=True)
            .from_string(tasks[clear]["loop"])
            .render(
                _playwright_pass_reports_dir=REPORTS_DIR,
                TEST_E2E_PLAYWRIGHT_LAST_FAILED_FILE=RECORD_FILE,
            )
        )
        self.assertIn(f"{REPORTS_DIR}/{RECORD_FILE}", removed)


class TestRetryRerunsOnlyTheUnfinishedTestsNegativeControls(unittest.TestCase):
    def test_a_command_that_always_narrows_is_caught(self) -> None:
        always = run_argv().replace(
            "if (_playwright_last_failed_staged is defined"
            " and _playwright_last_failed_staged is not skipped) else ''",
            "if true else ''",
        )
        self.assertNotEqual(always, run_argv())
        self.assertNotEqual(command_tail(SKIPPED, always), PLAIN_TAIL)

    def test_a_staging_condition_without_the_empty_check_is_caught(self) -> None:
        when = [
            item
            for item in role_task("03_run_pass.yml", STAGE)["when"]
            if "_playwright_last_failed_tests" not in item
        ]
        self.assertTrue(holds(when, **pass_vars({"failedTests": []})))

    def test_a_parse_without_the_rescue_is_caught(self) -> None:
        block = {
            key: value
            for key, value in role_task("03_run_pass.yml", PARSE).items()
            if key != "rescue"
        }
        variables = {"_playwright_last_failed": slurped("{")}
        self.assertIs(parsed(variables)["_playwright_last_failed_unreadable"], True)
        with self.assertRaises(ValueError):
            parsed(variables, block)


if __name__ == "__main__":
    unittest.main()
