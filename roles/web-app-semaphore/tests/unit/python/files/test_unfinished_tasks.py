from __future__ import annotations

import contextlib
import io
import unittest
import unittest.mock as mock
import urllib.error
from datetime import datetime, timedelta
from itertools import count

from ._unfinished_fake import FIRST, NOW, SECOND, TASKS, Tasks, ago, task

SECONDS = 10


def ids(tasks):
    """Args:
    tasks: some tasks.

    Returns:
        Their ids.
    """
    return [found["id"] for found in tasks]


class TestLeftBehind(unittest.TestCase):
    def search(self, *tasks):
        left = TASKS.left_behind(Tasks(tasks), {}, NOW, SECONDS)
        return list(left.queued), list(left.started)

    def test_finished_tasks_are_left_alone(self):
        finished = [task(n, status=s) for n, s in enumerate(TASKS.FINISHED, 1)]
        self.assertEqual(self.search(*finished), ([], []))

    def test_a_task_looking_for_a_free_runner_counts_as_queued(self):
        looking = task(1, status="starting")
        given = task(2, status="starting", used_runner_id=7)
        self.assertEqual(self.search(looking, given), ([1], [2]))

    def test_an_unfinished_task_behind_many_finished_ones_is_found(self):
        finished = [task(n, status="success") for n in range(2, 9)]
        self.assertEqual(self.search(task(1, status="running"), *finished), ([], [1]))

    def test_every_project_is_searched(self):
        tasks = task(1, status="running"), task(2, project_id=SECOND)
        self.assertEqual(self.search(*tasks), ([2], [1]))

    def test_a_task_the_new_server_took_is_not_touched(self):
        self.assertEqual(self.search(task(1), task(2, created=ago(-1))), ([1], []))

    def test_a_later_search_ends_at_the_last_task_of_each_project(self):
        server = Tasks([task(1), task(9, project_id=SECOND)])
        first = TASKS.left_behind(server, {}, NOW, SECONDS)
        server.rows[5] = task(5)
        later = TASKS.left_behind(server, first.newest, NOW, SECONDS)
        self.assertEqual((list(first.queued), list(later.queued)), ([1, 9], [5]))

    def test_a_task_ordered_during_the_search_is_left_for_the_later_one(self):
        server = Tasks([task(1), task(2, created=ago(0))])
        first = TASKS.left_behind(server, {}, NOW, SECONDS)
        self.assertEqual(first.newest, {FIRST: 1})

    def test_a_project_that_cannot_be_searched_holds_up_no_other(self):
        for trouble in ("broken", "silent"):
            server = Tasks([task(1), task(2, project_id=SECOND)])
            setattr(server, trouble, (FIRST,))
            with contextlib.redirect_stderr(io.StringIO()) as log:
                left = TASKS.left_behind(server, {}, NOW, SECONDS)
            with self.subTest(trouble=trouble):
                self.assertEqual((list(left.queued), left.failed), ([2], {FIRST}))
                self.assertIn(f"project {FIRST} was not searched", log.getvalue())

    def test_the_search_ends_at_the_oldest_unfinished_task(self):
        old = [task(number, status="success") for number in range(1, 41)]
        found = task(41, status="running")
        fresh = task(42, status="running", created=ago(-1))
        for name, tasks in (("a stop", [found]), ("a busy server", [found, fresh])):
            server = Tasks([*old, *tasks])
            later = mock.Mock(
                now=lambda _: NOW + timedelta(hours=2),
                fromisoformat=datetime.fromisoformat,
            )
            with mock.patch.object(TASKS, "datetime", later):
                left = TASKS.left_behind(server, {}, NOW, SECONDS)
            with self.subTest(name=name):
                self.assertEqual(list(left.started), [41])
                self.assertLessEqual(server.pages, 2)

    def test_a_task_ordered_while_the_server_counts_hides_no_older_one(self):
        done = task(2, status="success")
        server = Tasks([task(1), done, task(3, status="running", created=ago(-1))])
        server.stats = lambda _: [{"count_by_status": {"waiting": 1}}]
        early = mock.Mock(
            now=lambda _: NOW + timedelta(hours=1, seconds=1),
            fromisoformat=datetime.fromisoformat,
        )
        with mock.patch.object(TASKS, "datetime", early):
            left = TASKS.left_behind(server, {}, NOW, SECONDS)
        self.assertEqual(list(left.queued), [1])


class TestTheTimeOfASearch(unittest.TestCase):
    def search(self, tasks, seconds_for_each_look):
        """Args:
            tasks: the rows of the server.
            seconds_for_each_look: how far the clock goes with every look at it.

        Returns:
            The search, given SECONDS for each project.
        """
        clock = mock.Mock(
            monotonic=mock.Mock(side_effect=count(0, seconds_for_each_look))
        )
        with (
            mock.patch.object(TASKS, "time", clock),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return TASKS.left_behind(Tasks(tasks), {}, NOW, SECONDS)

    def test_a_list_that_takes_too_long_is_given_up(self):
        rows = [task(number) for number in range(1, 9)]
        other = task(9, project_id=SECOND)
        left = self.search([*rows, other], SECONDS / 4)
        self.assertEqual((left.failed, 9 in left.queued), ({FIRST}, True))

    def test_all_projects_together_have_a_limit(self):
        with mock.patch.object(TASKS, "SLOW_PROJECTS", 1):
            left = self.search([task(1), task(2, project_id=SECOND)], SECONDS / 3)
        self.assertEqual((list(left.queued), left.failed), ([1], {SECOND}))


class TestRounds(unittest.TestCase):
    def test_a_long_queue_holds_up_no_other_project(self):
        long = [task(number) for number in (4, 3, 2, 1)]
        other = [task(6, project_id=SECOND), task(5, project_id=SECOND)]
        turns = [ids(turn) for turn in TASKS.rounds(long + other)]
        self.assertEqual(turns, [[1, 5], [2, 6], [3], [4]])


class TestApi(unittest.TestCase):
    def test_a_refusal_carries_its_status_and_no_word_of_the_answer(self):
        body = io.BytesIO(b"the hidden answer")
        refusal = urllib.error.HTTPError("http://x/api/users", 500, "no", {}, body)
        with (
            mock.patch.object(TASKS.urllib.request, "urlopen", side_effect=refusal),
            self.assertRaises(TASKS.ApiError) as refused,
        ):
            TASKS.Api("http://x/api", "token").call("GET", "/users")
        self.assertEqual(str(refused.exception), "GET /users: HTTP 500")

    def test_an_answer_without_end_is_given_up(self):
        answer = io.BytesIO(b"[1, 2, 3]")
        with (
            mock.patch.object(TASKS, "ANSWER_BYTES", 5),
            mock.patch.object(TASKS.urllib.request, "urlopen", return_value=answer),
            self.assertRaisesRegex(ValueError, "too long"),
        ):
            TASKS.Api("http://x/api", "token").call("GET", "/users")

    def test_only_a_clear_refusal_ends_a_task_for_good(self):
        for error, passes in (
            (TASKS.ApiError("POST /tasks", 500), True),
            (TASKS.ApiError("POST /tasks", 401), True),
            (TimeoutError("late"), True),
            (KeyError("id"), True),
            (TASKS.ApiError("GET /templates", 400), True),
            (TASKS.ApiError("POST /tasks", 403), False),
            (TASKS.ApiError("GET /templates", 404), False),
        ):
            with self.subTest(error=error):
                self.assertEqual(TASKS.passes(error), passes)

    def test_a_task_that_cannot_be_stopped_holds_up_nothing(self):
        api = mock.Mock(call=mock.Mock(side_effect=TypeError("no answer")))
        with contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertFalse(TASKS.stop(api, task(1), "why"))
        self.assertIn("task 1 of project 10 stays unfinished", log.getvalue())


if __name__ == "__main__":
    unittest.main()
