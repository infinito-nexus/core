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
    SECRET_TAIL,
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
NARROWED_TAIL = [*PLAIN_TAIL[:2], " ".join([PLAIN_TAIL[2], *RETRY_ARGUMENTS])]
STAGED = {"changed": True, "dest": f"{STAGE_DIR}/{RECORD_FILE}"}
SKIPPED = {"changed": False, "skipped": True}
RECORD = {"status": "failed", "failedTests": ["a1b2-c3d4"]}
MAIN = "03_run_pass.yml"
NARROW_FILE = "03_run_pass/narrow_retry.yml"
NARROW = "🔁 Narrow the retry"
RESET = "🧽 Forget the record"
STAGE = "📋 Stage them"
SHOW = "💬 Show whether the retry"
CLEAR = "🧹 Remove the outputs"
RETRY_INCLUDE = "🔁 Retry failed roles"
NARROWED_CONDITION = "if (_playwright_last_failed_narrowed | bool) else ''"
FIXTURES = Path(__file__).parent / "fixtures"
NETWORK = CONFIG.parent / "personas" / "utils" / "network.js"
SET_FACT = "ansible.builtin.set_fact"
INCLUDE = "ansible.builtin.include_tasks"
SLURP = "ansible.builtin.slurp"


def record_file() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        stub = Path(tmp) / "node_modules" / "@playwright" / "test"
        stub.mkdir(parents=True)
        shutil.copyfile(FIXTURES / "playwright_test_stub.js", stub / "index.js")
        utils = Path(tmp) / "tests" / "personas" / "utils"
        utils.mkdir(parents=True)
        shutil.copyfile(NETWORK, utils / NETWORK.name)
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
    """Args:
        record: the record's JSON value, a ``str`` for the file's raw text,
            None for a missing file.

    Returns:
        What ``slurp`` registers for that record file.
    """
    if record is None:
        return {"failed": True, "msg": "file not found"}
    text = record if isinstance(record, str) else json.dumps(record)
    return {"content": base64.b64encode(text.encode()).decode()}


def set_facts(tasks: list[dict], facts: dict, variables: dict) -> dict:
    """Args:
        tasks: the parsed ``set_fact`` tasks, applied in order with each
            task's ``vars`` in scope.
        facts: the facts before the first task.
        variables: the include parameters, which outrank the facts.

    Returns:
        The facts after the last task.
    """
    for task in tasks:
        scope = {**facts, **variables}
        scope.update({k: render(v, **scope) for k, v in task.get("vars", {}).items()})
        facts = {
            **facts,
            **{
                k: render(v, **scope) if isinstance(v, str) else v
                for k, v in task[SET_FACT].items()
            },
        }
    return facts


def run_tasks(tasks: list[dict], facts: dict, variables: dict, record: Any) -> dict:
    """Args:
        tasks: the parsed tasks, run in order; a ``set_fact`` sets its facts,
            a ``slurp`` reads ``record``, an include runs its file, any other
            task with ``register`` registers ``STAGED``, a skipped one
            ``SKIPPED``.
        facts: the facts before the first task.
        variables: the include parameters, which outrank the facts.
        record: the first attempt's record as ``slurped`` takes it.

    Returns:
        The facts and registered results after the last task.
    """
    for task in tasks:
        if not holds(task.get("when", []), **{**facts, **variables}):
            if "register" in task:
                facts = {**facts, task["register"]: SKIPPED}
            continue
        if SET_FACT in task:
            facts = set_facts([task], facts, variables)
        elif INCLUDE in task:
            facts = run_tasks(role_tasks(task[INCLUDE]), facts, variables, record)
        elif SLURP in task:
            facts = {**facts, task["register"]: slurped(record)}
        elif "register" in task:
            facts = {**facts, task["register"]: STAGED}
    return facts


def pass_scope(
    record: Any,
    secrets: bool = False,
    retry: bool = True,
    earlier: dict | None = None,
    main: list[dict] | None = None,
    command: str = ARGV_VARS["TEST_E2E_PLAYWRIGHT_COMMAND"],
) -> dict:
    """Args:
        record: the first attempt's record as ``slurped`` takes it.
        secrets: whether the role ships a spec secrets template.
        retry: whether the pass belongs to the retry.
        earlier: the facts an earlier pass or role left, none when None.
        main: the tasks of ``03_run_pass.yml``, the role's own when None.
        command: the rendered ``TEST_E2E_PLAYWRIGHT_COMMAND``.

    Returns:
        The variables and facts the tasks after the narrowing see.
    """
    variables = {
        "TEST_E2E_PLAYWRIGHT_COMMAND": command,
        "_playwright_retry": retry,
        "_playwright_secrets_template_stat": {"stat": {"exists": secrets}},
        "_playwright_stage_dir": STAGE_DIR,
        "_playwright_pass_reports_dir": REPORTS_DIR,
        "application_id": "web-app-x",
        "TEST_E2E_PLAYWRIGHT_LAST_FAILED_FILE": RECORD_FILE,
    }
    tasks = role_tasks(MAIN) if main is None else main
    clear = next(i for i, task in enumerate(tasks) if task["name"].startswith(CLEAR))
    return {
        **run_tasks(tasks[:clear], dict(earlier or {}), variables, record),
        **variables,
    }


def command_tail(scope: dict, argv: str | None = None) -> list:
    """Args:
        scope: the variables and facts of the pass, as ``pass_scope`` returns.
        argv: the argv expression, the run task's own when None.

    Returns:
        What the run's container executes after the image.
    """
    rendered = render(
        argv or run_argv(),
        **{
            **ARGV_VARS,
            "TEST_E2E_PLAYWRIGHT_RETRY_ARGUMENTS": RETRY_ARGUMENTS,
            "TEST_E2E_PLAYWRIGHT_MASK_ARGV": [],
            PATH_FACT: SECRETS_DIR,
            **scope,
        },
    )
    return rendered[rendered.index(ARGV_VARS["TEST_E2E_PLAYWRIGHT_IMAGE"]) + 1 :]


def mount(target: str) -> list[str]:
    """Args:
        target: the container path the plain run mounts, such as ``/e2e``.

    Returns:
        The host path and the container path of that mount.
    """
    mounted = render(
        run_argv(),
        **ARGV_VARS,
        TEST_E2E_PLAYWRIGHT_MASK_ARGV=[],
        _playwright_secrets_template_stat={"stat": {"exists": False}},
        **{PATH_FACT: SECRETS_DIR},
    )
    return next(
        item.split(":")[:2] for item in mounted if str(item).endswith(f":{target}")
    )


def position(tasks: list[dict], prefix: str) -> int:
    """Args:
        tasks: the parsed tasks of one file.
        prefix: the start of the task name.

    Returns:
        The index of the first task whose name starts with ``prefix``.
    """
    return next(i for i, task in enumerate(tasks) if task["name"].startswith(prefix))


class TestRetryRerunsOnlyTheUnfinishedTests(unittest.TestCase):
    def test_every_record_state_picks_the_unfinished_tests_or_the_whole_suite(
        self,
    ) -> None:
        for case, record, secrets, tail in (
            ("failed tests recorded", RECORD, False, NARROWED_TAIL),
            ("no record: crashed before results", None, False, PLAIN_TAIL),
            ("record lists no test", {"failedTests": []}, False, PLAIN_TAIL),
            ("record without the key", {"status": "interrupted"}, False, PLAIN_TAIL),
            ("failed tests a string", {"failedTests": "a1b2-c3d4"}, False, PLAIN_TAIL),
            ("failed tests a mapping", {"failedTests": {"a1b2": 1}}, False, PLAIN_TAIL),
            ("record no object", ["a1b2-c3d4"], False, PLAIN_TAIL),
            ("spec secrets run", RECORD, True, SECRET_TAIL),
        ):
            with self.subTest(case=case):
                self.assertEqual(
                    command_tail(pass_scope(record, secrets=secrets)), tail
                )

    def test_a_command_with_shell_separator_characters_reruns_the_whole_suite(
        self,
    ) -> None:
        for chained in (
            'npx playwright test; rc=$?; exit "$rc"',
            "npx playwright test && true",
            "npx playwright test || true",
            "npx playwright test | tee /reports/out.txt",
            "npx playwright test\nexit 0",
            "npx playwright test --grep 'a|b'",
        ):
            with self.subTest(command=chained):
                self.assertEqual(
                    command_tail(pass_scope(RECORD, command=chained)),
                    [*PLAIN_TAIL[:2], chained],
                )

    def test_a_first_attempt_runs_the_whole_suite_whatever_the_record(self) -> None:
        self.assertEqual(command_tail(pass_scope(RECORD, retry=False)), PLAIN_TAIL)

    def test_a_broken_record_fails_the_parse_loudly(self) -> None:
        for case, record in (
            ("empty record file", ""),
            ("record not JSON", '{"failedTests": ['),
        ):
            with self.subTest(case=case), self.assertRaises(ValueError):
                pass_scope(record)

    def test_a_first_attempt_after_an_earlier_narrowed_retry_runs_the_whole_suite(
        self,
    ) -> None:
        earlier = pass_scope(RECORD)
        self.assertEqual(command_tail(earlier), NARROWED_TAIL)
        for case, record, retry in (
            ("first attempt", RECORD, False),
            ("retry without a record", None, True),
        ):
            with self.subTest(case=case):
                self.assertEqual(
                    command_tail(pass_scope(record, retry=retry, earlier=earlier)),
                    PLAIN_TAIL,
                )

    def test_the_retry_reads_the_file_the_staging_writes_through_the_stage_mount(
        self,
    ) -> None:
        dest = (
            environment()
            .from_string(role_task(NARROW_FILE, STAGE)["ansible.builtin.copy"]["dest"])
            .render(**pass_scope(None))
        )
        host, container = mount("/e2e")
        read = next(
            word.split("=", 1)[1]
            for word in RETRY_ARGUMENTS
            if word.startswith("--last-failed-file=")
        )
        self.assertEqual(read, dest.replace(host, container, 1))

    def test_the_message_renders_for_every_outcome_and_tells_them_apart(self) -> None:
        msg = role_task(NARROW_FILE, SHOW)["ansible.builtin.debug"]["msg"]
        record = {"status": "failed", "failedTests": ["a", "b", "c"]}
        env = environment()
        by_reason: dict[str, set[str]] = {}
        plain = ARGV_VARS["TEST_E2E_PLAYWRIGHT_COMMAND"]
        for reason, found, secrets, command in (
            ("narrowed", record, False, plain),
            ("crashed", None, False, plain),
            ("empty", {"failedTests": []}, False, plain),
            ("empty", {"failedTests": "a"}, False, plain),
            ("empty", {"failedTests": []}, False, f"{plain}; exit 0"),
            ("secrets", record, True, plain),
            ("chained", record, False, f"{plain}; exit 0"),
        ):
            by_reason.setdefault(reason, set()).add(
                env.from_string(msg).render(
                    **pass_scope(found, secrets=secrets, command=command)
                )
            )
        self.assertEqual([len(m) for m in by_reason.values()], [1] * len(by_reason))
        self.assertEqual(len(set().union(*by_reason.values())), len(by_reason))

    def test_only_the_retry_include_enables_the_narrowing(self) -> None:
        when = role_task(MAIN, NARROW)["when"]
        includes = [
            task
            for task in role_tasks("01_setup/orchestrate.yml")
            if task.get(INCLUDE) == "02_run_one.yml"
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
        host, container = mount("/reports")
        written = record_file()
        slurp = role_task(NARROW_FILE, "📖 Read the tests")
        read = environment().from_string(slurp[SLURP]["src"]).render(**pass_scope(None))
        self.assertEqual(written.replace(container, host, 1), read)

    def test_the_retry_reads_the_record_before_every_pass_removes_it(self) -> None:
        tasks = role_tasks(MAIN)
        clear = position(tasks, CLEAR)
        self.assertLess(position(tasks, NARROW), clear)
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
        always = run_argv().replace(NARROWED_CONDITION, "if true else ''")
        self.assertNotEqual(command_tail(pass_scope(None), always), PLAIN_TAIL)

    def test_a_staging_condition_without_the_empty_check_is_caught(self) -> None:
        when = [
            item
            for item in role_task(NARROW_FILE, STAGE)["when"]
            if "_playwright_last_failed_tests" not in item
        ]
        self.assertTrue(holds(when, **pass_scope({"failedTests": []})))

    def test_a_staging_condition_without_the_separator_check_is_caught(self) -> None:
        when = [
            item
            for item in role_task(NARROW_FILE, STAGE)["when"]
            if "TEST_E2E_PLAYWRIGHT_COMMAND" not in item
        ]
        self.assertTrue(holds(when, **pass_scope(RECORD, command="npx x; exit 0")))

    def test_a_run_pass_without_the_reset_is_caught(self) -> None:
        earlier = pass_scope(RECORD)
        unreset = [t for t in role_tasks(MAIN) if not t["name"].startswith(RESET)]
        self.assertEqual(
            command_tail(
                pass_scope(RECORD, retry=False, earlier=earlier, main=unreset)
            ),
            NARROWED_TAIL,
        )

    def test_a_reset_gated_on_the_retry_is_caught(self) -> None:
        earlier = pass_scope(RECORD)
        retry_only = role_task(MAIN, NARROW)["when"]
        gated = [
            {**t, "when": retry_only} if t["name"].startswith(RESET) else t
            for t in role_tasks(MAIN)
        ]
        self.assertEqual(
            command_tail(pass_scope(RECORD, retry=False, earlier=earlier, main=gated)),
            NARROWED_TAIL,
        )


if __name__ == "__main__":
    unittest.main()
