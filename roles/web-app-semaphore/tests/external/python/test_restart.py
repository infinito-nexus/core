"""Restart a real Semaphore in the middle of its tasks.

External: pulls the images of Semaphore and PostgreSQL from their registry,
since only the real server shows which tasks its restart loses.
"""

from __future__ import annotations

import importlib
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from tests.external.roles.test_e2e_playwright_spec_secrets_masked import BLOCKER

from ._semaphore_lab import ADMIN, FINISHED, UNIT, WAIT, Lab

_programs = importlib.import_module(f"{UNIT}.files._unfinished_fake")

LONG = 600
SHORT = 1
BUSY = 8


class Restart:
    """One order runs, one waits for it, a customer's one waits for the runner.

    The customer emptied the own address before the deploy applied its rule.

    Args:
        case: owns the lab, which its cleanup removes.
        settles: see :class:`Lab`.
    """

    def __init__(self, case: type[unittest.TestCase], settles: bool) -> None:
        folder = tempfile.TemporaryDirectory()
        case.addClassCleanup(folder.cleanup)
        self.lab = lab = Lab(Path(folder.name), settles)
        lab.pull(case("setUp"))
        case.addClassCleanup(lab.stop)
        lab.start_server()
        lab.add_runner(parallel=1)
        self.first, self.template = lab.add_project("first", WAIT)
        self.second, other = lab.add_project("second", WAIT)
        self.customer, client = lab.add_account("customer")
        self.client = client
        self.take_address("")
        lab.keep_addresses()
        member = {"user_id": self.customer, "role": "task_runner"}
        lab.admin.call("POST", f"/project/{self.second}/users", member)
        self.running = self.order(LONG)
        lab.until(lambda: self.is_running(self.running), "the start of the long task")
        self.queued = self.order(SHORT)
        self.theirs = lab.order(client, self.second, other, SECONDS_TO_RUN=SHORT)
        lab.restart_server()
        self.next = self.order(SHORT)
        lab.until(
            lambda: lab.status(self.first, self.next) in FINISHED, "the next task's end"
        )

    def take_address(self, address: str) -> None:
        """
        Args:
            address: what the customer enters as the address of the own account.
        """
        path = f"/users/{self.customer}"
        account = self.client.call("GET", path)
        self.client.call("PUT", path, {**account, "email": address})

    def order(self, seconds: int) -> int:
        """
        Args:
            seconds: how long the task of the first project runs.

        Returns:
            The id of the task.
        """
        return self.lab.order(
            self.lab.admin, self.first, self.template, SECONDS_TO_RUN=seconds
        )

    def is_running(self, task: int) -> bool:
        """
        Args:
            task: a task of the first project.
        """
        return self.lab.status(self.first, task) == "running"

    def unfinished(self) -> set[int]:
        """
        Returns:
            The ids of the unfinished tasks of both projects.
        """
        tasks = self.lab.tasks(self.first) | self.lab.tasks(self.second)
        return {t["id"] for t in tasks.values() if t["status"] not in FINISHED}

    def successor(self, project: int, task: int) -> dict:
        """
        Args:
            project: the project of the task.
            task: a task the restart met in the queue.

        Returns:
            The one task that took its place.
        """
        (found,) = [
            other
            for other in self.lab.tasks(project).values()
            if f"task {task})" in other.get("message", "")
        ]
        return found


@unittest.skipIf(BLOCKER, BLOCKER)
class TestRestartInTheMiddleOfATask(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.met = Restart(cls, settles=True)
        cls.lab = cls.met.lab
        cls.lab.until(lambda: not cls.met.unfinished(), "the end of every task")

    def setUp(self) -> None:
        if not hasattr(self, "met"):
            self.skipTest("the lab did not start")

    def test_the_task_the_restart_cut_off_is_no_success(self) -> None:
        self.assertEqual(self.lab.status(self.met.first, self.met.running), "stopped")

    def test_the_runner_ends_the_job_of_the_task_the_restart_cut_off(self) -> None:
        self.assertRegex(
            self.lab.log("runner"),
            rf"reported the task as terminated.*task_id={self.met.running}\b",
        )

    def test_the_next_task_of_the_same_template_runs(self) -> None:
        self.assertEqual(self.lab.status(self.met.first, self.met.next), "success")

    def test_a_queued_task_runs_under_a_new_number_that_names_the_old_one(self) -> None:
        for project, task in (
            (self.met.first, self.met.queued),
            (self.met.second, self.met.theirs),
        ):
            with self.subTest(task=task):
                old = self.lab.tasks(project)[task]
                new = self.met.successor(project, task)
                self.assertEqual((old["status"], new["status"]), ("stopped", "success"))
                self.assertTrue(new["message"].startswith(old["message"]))
                for field in ("template_id", "user_id", "environment"):
                    self.assertEqual(new[field], old[field], field)

    def test_a_customers_task_stays_the_customers(self) -> None:
        new = self.met.successor(self.met.second, self.met.theirs)
        self.assertEqual(new["user_id"], self.met.customer)

    def test_no_account_makes_a_lookup_by_name_find_two(self) -> None:
        for address in ("", ADMIN):
            with (
                self.subTest(address=address),
                self.assertRaisesRegex(AssertionError, "answered 400"),
            ):
                self.met.take_address(address)
        self.lab.log_in(ADMIN, self.lab.password)

    def test_no_token_of_the_start_stays(self) -> None:
        names = [t["name"] for t in self.lab.admin.call("GET", "/user/tokens")]
        self.assertEqual(names, [""])

    def test_an_order_taken_back_never_runs_and_holds_up_nobody(self) -> None:
        lab, start = self.lab, datetime.now(UTC)
        successor, withdraw = _programs.ORDERS.successor, _programs.TASKS.withdraw
        project, template = lab.add_project("third", WAIT)

        def order(seconds: int) -> int:
            return lab.order(lab.admin, project, template, SECONDS_TO_RUN=seconds)

        running = order(BUSY)
        lab.until(lambda: lab.status(project, running) == "running", "its start")
        queued = order(SHORT)
        old = lab.tasks(project)[queued]
        path = f"/project/{project}/tasks"
        new = lab.admin.call("POST", path, successor(old))["id"]
        last = order(SHORT)
        self.assertFalse(withdraw(lab.admin, old, start))
        lab.until(lambda: lab.status(project, last) in FINISHED, "the last task's end")
        found = lab.tasks(project)
        self.assertEqual(
            [found[task]["status"] for task in (queued, new, last)],
            ["success", "stopped", "success"],
        )
        self.assertNotIn("start", found[new])
        ran = lab.admin.call("POST", path, successor(found[last]))["id"]
        lab.until(lambda: lab.status(project, ran) in FINISHED, "its end")
        self.assertTrue(withdraw(lab.admin, found[last], start))
        self.assertEqual(lab.status(project, ran), "success")

    def test_a_restart_without_unfinished_tasks_orders_nothing(self) -> None:
        before = self.lab.tasks(self.met.first), self.lab.tasks(self.met.second)

        def only_tini_names_the_program() -> bool:
            return self.lab.compose("top", "semaphore").count("start_server.py") == 1

        self.lab.restart_server()
        self.lab.until(only_tini_names_the_program, "the end of the start program")
        after = self.lab.tasks(self.met.first), self.lab.tasks(self.met.second)
        self.assertEqual(after, before)


@unittest.skipIf(BLOCKER, BLOCKER)
class TestRestartOfTheImageAlone(unittest.TestCase):
    def test_negative_control_the_tasks_stay_unfinished(self) -> None:
        met = Restart(type(self), settles=False)
        self.assertEqual(met.unfinished(), {met.running, met.queued, met.theirs})


if __name__ == "__main__":
    unittest.main()
