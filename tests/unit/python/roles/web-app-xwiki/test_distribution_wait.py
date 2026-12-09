from __future__ import annotations

import datetime as dt
import importlib.util
import json
import re
import unittest
from typing import Any

from ansible.plugins.filter.core import FilterModule as AnsibleFilters
from ansible.plugins.test.core import TestModule as AnsibleTests
from jinja2 import Environment

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-xwiki"
MANAGER_OPS = ROLE / "tasks/02_manager_ops.yml"
WAIT = ROLE / "tasks/utils/distribution_ready.yml"
HTTP = ROLE / "tasks/utils/http.yml"
FILTERS = ROLE / "filter_plugins/xwiki_filters.py"
ROLE_VARS = ROLE / ROLE_FILE_VARS_MAIN
WAIT_INCLUDE = "utils/distribution_ready.yml"
WAIT_RESULT = "xwiki_distribution"
CONTENT_STEP = re.compile(r"^0[3-8]_[a-z_]+\.yml$")
UI = "org.xwiki.platform:xwiki-platform-distribution-flavor-mainwiki"
NOW = 1_800_000_000.0
FINISHED = {
    "running": "false",
    "job": "FINISHED",
    "dstate": "NEW",
    "error": "",
    "ui_id": UI,
    "ui_version": "18.10.0",
    "installed_version": "18.10.0",
    "installed_valid": "true",
}
RUNNING = {**FINISHED, "running": "true", "job": "RUNNING"}

_spec = importlib.util.spec_from_file_location("xwiki_filters", FILTERS)
_filters = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_filters)


def answer(facts: dict[str, str]) -> str:
    """Build the body XWiki serves for the checker page.

    Args:
        facts: the key/value pairs the page prints.

    Returns:
        The rendered page body.
    """
    pairs = ";".join(f"{key}={value}" for key, value in facts.items())
    return f"<p>DISTRIBUTION::{pairs}</p>"


def fake_now(utc: bool = False) -> dt.datetime:
    """Stand in for Ansible's ``now`` at the fixed instant ``NOW``.

    Args:
        utc: like Ansible's ``now``: naive UTC wall time instead of naive
            local wall time.

    Returns:
        The fixed instant as a naive datetime, as Ansible returns it.
    """
    instant = dt.datetime.fromtimestamp(NOW, tz=dt.UTC)
    if utc:
        return instant.replace(tzinfo=None)
    return instant.astimezone().replace(tzinfo=None)


def jinja() -> Environment:
    """Return a Jinja environment with Ansible's and the role's filters.

    Returns:
        The environment.
    """
    env = Environment(autoescape=True)
    env.filters.update(AnsibleFilters().filters())
    env.filters.update(_filters.FilterModule().filters())
    env.tests.update(AnsibleTests().tests())
    env.globals["now"] = fake_now
    return env


def wait_tasks() -> list[dict[str, Any]]:
    """Return the wait's tasks with its block flattened in place.

    Returns:
        The tasks, block members after their parent.
    """
    flat: list[dict[str, Any]] = []
    for task in load_yaml_str(read_text(str(WAIT))):
        flat.append(task)
        for key in ("block", "rescue", "always"):
            flat.extend(task.get(key) or [])
    return flat


def content_steps_before_wait(tasks: list[dict[str, Any]]) -> list[str]:
    """Return the content steps that run before the distribution wait.

    Args:
        tasks: the parsed task list of tasks/02_manager_ops.yml.

    Returns:
        Every 03..08 include placed ahead of the first wait; all of them
        when no wait exists.
    """
    names = [str(task.get("include_tasks") or "") for task in tasks]
    limit = names.index(WAIT_INCLUDE) if WAIT_INCLUDE in names else len(names)
    return [name for name in names[:limit] if CONTENT_STEP.match(name)]


def poll_stops(
    markers: list[str],
    content: str | None,
    deadline: float | None = None,
) -> bool:
    """Evaluate http.yml's ``until`` after one attempt.

    Args:
        markers: the retry markers the poll passes.
        content: the 200 page body, ``None`` for a connection failure.
        deadline: the epoch deadline the poll passes, ``None`` for none.

    Returns:
        ``True`` when the retries end.
    """
    send = load_yaml_str(read_text(str(HTTP)))[0]["block"][0]
    if content is None:
        result = {"rc": 1, "stdout": "", "stderr": "TimeoutError: timed out"}
    else:
        result = {
            "rc": 0,
            "stdout": json.dumps({"status": 200, "content": content}),
        }
    context: dict[str, Any] = {
        "_xwiki_http": result,
        "xwiki_http_status": [200],
        "xwiki_http_retry_markers": markers,
    }
    if deadline is not None:
        context["xwiki_http_deadline"] = str(deadline)
    env = jinja()
    return all(env.compile_expression(cond)(**context) for cond in send["until"])


def deploy_goes_on(content: str) -> bool:
    """Evaluate the wait's closing assert for the answer the poll ended on.

    Args:
        content: the page body.

    Returns:
        ``True`` when the content steps may run.
    """
    check = next(t for t in wait_tasks() if "ansible.builtin.assert" in t)
    env = jinja()
    context = {WAIT_RESULT: {"content": content}}
    for name, value in (check.get("vars") or {}).items():
        context[name] = env.from_string(value).render(**context)
    that = check["ansible.builtin.assert"]["that"]
    conditions = that if isinstance(that, list) else [that]
    return all(env.compile_expression(cond)(**context) for cond in conditions)


class TestDistributionWait(unittest.TestCase):
    def setUp(self) -> None:
        self.tasks = load_yaml_str(read_text(str(MANAGER_OPS)))
        self.markers = next(
            task["vars"]["xwiki_http_retry_markers"]
            for task in wait_tasks()
            if (task.get("vars") or {}).get("xwiki_http_result") == WAIT_RESULT
        )

    def assert_stops_and_fails(self, content: str) -> None:
        self.assertTrue(poll_stops(self.markers, content), content)
        self.assertFalse(deploy_goes_on(content), content)

    def test_every_content_step_waits_for_the_distribution_job(self) -> None:
        self.assertEqual(
            content_steps_before_wait(self.tasks),
            [],
            "the distribution job installs the flavor (XWikiPreferences, "
            "Main.WebHome, the rights pages) minutes after REST answers; a "
            "content step ahead of the wait reads them before they exist",
        )

    def test_negative_control_a_content_step_ahead_of_the_wait_is_caught(
        self,
    ) -> None:
        waits = [t for t in self.tasks if t.get("include_tasks") == WAIT_INCLUDE]
        moved = [t for t in self.tasks if t not in waits] + waits
        self.assertTrue(content_steps_before_wait(moved))

    def test_a_running_job_keeps_the_poll_going_before_the_deadline(self) -> None:
        for job in ("RUNNING", "NONE", "ABSENT"):
            body = answer({**RUNNING, "job": job})
            self.assertFalse(poll_stops(self.markers, body, NOW + 1), body)

    def test_the_deadline_ends_the_poll_on_a_running_job(self) -> None:
        body = answer(RUNNING)
        self.assertTrue(poll_stops(self.markers, body, NOW))
        self.assertFalse(deploy_goes_on(body))

    def test_the_deadline_ends_the_poll_on_a_hung_wiki(self) -> None:
        self.assertTrue(poll_stops(self.markers, None, NOW))

    def test_negative_control_without_a_deadline_a_hung_wiki_keeps_retrying(
        self,
    ) -> None:
        self.assertFalse(poll_stops(self.markers, None))
        self.assertFalse(poll_stops(self.markers, None, NOW + 1))

    def test_fast_polls_cannot_run_out_before_the_deadline(self) -> None:
        env = jinja()
        values = load_yaml_str(read_text(str(ROLE_VARS)))
        context: dict[str, Any] = {}
        for name in (
            "XWIKI_DISTRIBUTION_BUDGET",
            "XWIKI_DISTRIBUTION_POLL_DELAY",
            "XWIKI_DISTRIBUTION_POLLS",
        ):
            context[name] = int(env.from_string(str(values[name])).render(**context))
        self.assertGreaterEqual(
            context["XWIKI_DISTRIBUTION_POLLS"]
            * context["XWIKI_DISTRIBUTION_POLL_DELAY"],
            context["XWIKI_DISTRIBUTION_BUDGET"],
            "every retry sleeps the delay, so fewer polls than budget/delay "
            "would end the wait before its deadline",
        )

    def test_a_finished_job_with_its_ui_installed_lets_the_deploy_go_on(
        self,
    ) -> None:
        body = answer(FINISHED)
        self.assertTrue(poll_stops(self.markers, body, NOW + 1))
        self.assertTrue(deploy_goes_on(body))

    def test_a_wiki_without_a_default_ui_goes_on_once_the_job_ended(self) -> None:
        body = answer({**FINISHED, "ui_id": "", "ui_version": ""})
        self.assertTrue(deploy_goes_on(body))

    def test_an_answer_lacking_any_fact_stops_the_deploy(self) -> None:
        for key in FINISHED:
            facts = {k: v for k, v in FINISHED.items() if k != key}
            with self.subTest(missing=key):
                self.assert_stops_and_fails(answer(facts))

    def test_a_finished_job_whose_ui_install_failed_stops_the_deploy(self) -> None:
        self.assert_stops_and_fails(
            answer({**FINISHED, "installed_version": "", "installed_valid": "false"})
        )

    def test_a_ui_on_another_version_stops_the_deploy(self) -> None:
        self.assert_stops_and_fails(
            answer({**FINISHED, "installed_version": "17.10.0"})
        )

    def test_an_invalid_ui_stops_the_deploy(self) -> None:
        self.assert_stops_and_fails(answer({**FINISHED, "installed_valid": "false"}))

    def test_a_job_error_stops_the_deploy(self) -> None:
        self.assert_stops_and_fails(answer({**FINISHED, "error": "plan failed"}))

    def test_a_job_waiting_for_an_answer_stops_the_deploy(self) -> None:
        self.assert_stops_and_fails(answer({**FINISHED, "job": "WAITING"}))

    def test_a_checker_exception_stops_the_deploy_at_once(self) -> None:
        self.assert_stops_and_fails(
            answer({"running": "false", "exception": "NullPointerException"})
        )

    def test_a_macro_error_without_facts_stops_the_deploy_at_once(self) -> None:
        self.assert_stops_and_fails(
            '<div class="box errormessage">Failed to execute the [groovy] macro</div>'
        )

    def test_negative_control_without_markers_a_running_job_ends_the_poll(
        self,
    ) -> None:
        self.assertTrue(poll_stops([], answer(RUNNING)))


if __name__ == "__main__":
    unittest.main()
