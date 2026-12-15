from __future__ import annotations

import unittest
import unittest.mock as mock

from ._semaphore_fake import FINISHED, load_project

PROJECT_ID = 7
TEMPLATE_ID = 9
STARTED = "2026-12-14T00:52:27Z"
NO_START = object()


class StopRace:
    """Args:
    tasks: ``{task_id: start}``, ``start`` ``NO_START`` for a task no runner
        ever ran, which then carries no ``start`` key, as Semaphore v2.20.24
        omits it, and None for one that carries an explicit null; a stop
        without ``force`` leaves every task ``stopping`` for good, as
        Semaphore does for one its runner never picked up.
    forced_ends: whether a forced stop ends the task.
    """

    def __init__(self, tasks, forced_ends=True):
        self.tasks = {
            task_id: {"id": task_id, "status": "starting"}
            | ({} if start is NO_START else {"start": start})
            for task_id, start in tasks.items()
        }
        self.forced_ends = forced_ends
        self.stops = []

    def call(self, method, path, body=None):
        if path == f"/project/{PROJECT_ID}/templates/{TEMPLATE_ID}/tasks":
            return [dict(task) for task in self.tasks.values()]
        task_id = int(path.split("/")[4])
        task = self.tasks[task_id]
        if method == "POST":
            self.stops.append((task_id, body["force"]))
            ended = body["force"] and self.forced_ends
            task["status"] = "stopped" if ended else "stopping"
        return dict(task)


class StopTasksTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_project()

    def stop(self, api):
        sleeps, changes = [], []
        stopped = self.mod.stop_tasks(
            api, [(PROJECT_ID, TEMPLATE_ID)], changes, sleeps.append
        )
        return stopped, sleeps, changes

    def test_a_task_no_runner_ever_ran_gets_a_forced_stop_after_the_grace(self):
        api = StopRace({19: NO_START})
        stopped, sleeps, _ = self.stop(api)
        self.assertEqual(stopped, 1)
        self.assertEqual(api.stops, [(19, False), (19, True)])
        self.assertEqual(sum(sleeps), self.mod.STOP_TIMEOUT)
        self.assertIn(api.tasks[19]["status"], FINISHED)

    def test_a_task_whose_start_is_an_explicit_null_counts_as_never_started(self):
        api = StopRace({19: None})
        self.assertEqual(self.stop(api)[0], 1)
        self.assertEqual(api.stops, [(19, False), (19, True)])
        self.assertIn(api.tasks[19]["status"], FINISHED)

    def test_a_task_that_started_is_never_forced_and_fails_naming_it(self):
        api = StopRace({19: NO_START, 32: STARTED})
        with self.assertRaisesRegex(self.mod.ApiError, r"the tasks 32 are still"):
            self.stop(api)
        self.assertEqual(api.stops, [(19, False), (32, False), (19, True)])

    def test_a_forced_task_still_unfinished_fails_naming_its_whole_wait(self):
        api = StopRace({19: NO_START, 32: STARTED}, forced_ends=False)
        with self.assertRaisesRegex(
            self.mod.ApiError,
            rf"the tasks 32 are still unfinished {self.mod.STOP_TIMEOUT} seconds "
            rf"after their stop; the tasks 19 are still unfinished "
            rf"{self.mod.STOP_TIMEOUT + self.mod.FORCE_STOP_TIMEOUT} seconds",
        ):
            self.stop(api)

    def test_a_rejected_task_is_finished_and_never_stopped(self):
        api = StopRace({19: STARTED})
        api.tasks[19]["status"] = "rejected"
        stopped, sleeps, changes = self.stop(api)
        self.assertEqual((stopped, api.stops, sleeps, changes), (0, [], [], []))

    def test_negative_control_without_rejected_a_rejected_task_blocks(self):
        api = StopRace({19: STARTED})
        api.tasks[19]["status"] = "rejected"
        with (
            mock.patch.object(
                self.mod, "FINISHED_STATUSES", ("success", "error", "stopped")
            ),
            self.assertRaisesRegex(self.mod.ApiError, r"the tasks 19 are still"),
        ):
            self.stop(api)

    def test_negative_control_without_the_force_the_never_started_task_blocks(self):
        api = StopRace({19: NO_START})
        with (
            mock.patch.object(self.mod, "never_started", lambda pending: []),
            self.assertRaisesRegex(self.mod.ApiError, r"the tasks 19 are still"),
        ):
            self.stop(api)
        self.assertEqual(api.stops, [(19, False)])

    def test_negative_control_a_check_blind_to_start_forces_a_started_task(self):
        api = StopRace({32: STARTED})
        with mock.patch.object(
            self.mod, "never_started", lambda pending: [(p, t) for p, t, _ in pending]
        ):
            self.stop(api)
        self.assertIn((32, True), api.stops)

    def test_negative_control_a_check_for_a_missing_start_key_blocks_on_null(self):
        api = StopRace({19: None})
        with (
            mock.patch.object(
                self.mod,
                "never_started",
                lambda pending: [
                    (p, t) for p, t, task in pending if "start" not in task
                ],
            ),
            self.assertRaisesRegex(self.mod.ApiError, r"the tasks 19 are still"),
        ):
            self.stop(api)
        self.assertEqual(api.stops, [(19, False)])


if __name__ == "__main__":
    unittest.main()
