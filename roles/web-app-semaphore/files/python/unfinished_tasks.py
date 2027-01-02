"""Find the tasks a stop of Semaphore left unfinished and tell what becomes of them.

The server mounts this file beside ``start_server.py`` and
``waiting_orders.py``, which decides about the orders. It uses nothing of
``project.py``, because a change of a mounted file restarts the server, and a
restart ends the running task of every customer.

Exports:
    Api, ApiError: a client of the server and what a refused request raises.
    Left, nothing_left: what a search found, and what is known before the first.
    left_behind: searches every project for unfinished tasks.
    joined: puts two searches together.
    look_again: takes up what was ordered since the last search.
    rounds: the order in which queued tasks are ordered again.
    obstacle: why a queued task is not ordered again.
    passes: whether an error may be gone at the next try.
    stop: ends a task and tells whether that worked.
    withdraw: takes back what already took the place of a queued task.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from itertools import islice, zip_longest
from typing import NamedTuple

from waiting_orders import (
    FINISHED,
    first_number,
    is_overtaken,
    may_expire,
    overtakes,
    replaces,
)

ANSWER_SECONDS = 10
ANSWER_BYTES = 32 * 1024**2
QUEUED = frozenset({"waiting", "starting"})
ORIGINS = ("user_id", "schedule_id", "integration_id")
PAGE = 100
UNSTORED_SURVEY = "secret"
REFUSALS = frozenset({403, 404, 409, 422})
SLOW_PROJECTS = 12
SURELY_COUNTED = timedelta(seconds=5)


class ApiError(Exception):
    """Args:
    request: the method and the path.
    status: the HTTP status the server answered with.
    """

    def __init__(self, request, status):
        super().__init__(f"{request}: HTTP {status}")
        self.status = status


class Api:
    """Args:
    root: the API root of the server.
    token: a token of the account to act as.
    """

    def __init__(self, root, token):
        self.root = root
        self.token = token

    def call(self, method, path, body=None):
        """Args:
            method: the HTTP method.
            path: the path below the API root.
            body: what is sent as JSON, None to send nothing.

        Returns:
            The decoded answer, None for an empty one.

        Raises:
            ApiError: the server answered with an error.
            OSError: it did not answer in time or at all.
            ValueError: the answer is longer than ANSWER_BYTES or no JSON.
        """
        sent = None if body is None else json.dumps(body).encode()
        headers = {"Authorization": f"Bearer {self.token}"}
        request = urllib.request.Request(  # noqa: S310 - fixed loopback URL
            self.root + path, sent, headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=ANSWER_SECONDS) as answer:  # noqa: S310 - fixed loopback URL
                text = answer.read(ANSWER_BYTES + 1)
        except urllib.error.HTTPError as error:
            raise ApiError(f"{method} {path}", error.code) from None
        if len(text) > ANSWER_BYTES:
            raise ValueError(f"{method} {path}: the answer is too long")
        return json.loads(text) if text.strip() else None


class Left(NamedTuple):
    """Args:
    queued: the unfinished tasks no runner ever got, by their id.
    started: the other unfinished tasks, by their id.
    replaced: project and id of the queued tasks an earlier start ordered
        again. Anybody may write such a message, so it counts in its own
        project alone.
    overtaken: what :func:`waiting_orders.overtakes` names, with the newest
        task for each.
    newest: the highest id of the last server in each project that has tasks.
    failed: the projects that were not searched to their end.
    """

    queued: dict
    started: dict
    replaced: set
    overtaken: dict
    newest: dict
    failed: set


class Reach(NamedTuple):
    """Args:
    end: the task id a search ends at.
    before: only tasks ordered before this moment count as left behind.
    seconds: how long it may still take.
    """

    end: int
    before: datetime
    seconds: float


def nothing_left():
    """Returns:
    A :class:`Left` without a task.
    """
    return Left({}, {}, set(), {}, {}, set())


def report(line):
    """Args:
    line: what happened, without a value of a task.
    """
    print(f"start_server.py: {line}", file=sys.stderr, flush=True)


def created(task):
    """Args:
    task: a task of the API.

    Returns:
        When it was ordered.
    """
    return datetime.fromisoformat(task["created"])


def unfinished_count(api, project_id):
    """Args:
    api: a client of the administrator.
    project_id: the project.

    Returns:
        How many of its tasks never finished.
    """
    return sum(
        count
        for day in api.call("GET", f"/project/{project_id}/stats")
        for status, count in day["count_by_status"].items()
        if status not in FINISHED
    )


def tasks_newest_first(api, project_id):
    """Args:
    api: a client of the administrator.
    project_id: the project.

    Yields:
        Its tasks, the newest first.
    """
    path = f"/project/{project_id}/tasks/last?count={PAGE}"
    page = api.call("GET", path)
    while page:
        yield from page
        page = api.call("GET", f"{path}&before={page[-1]['id']}")


def never_started(task):
    """Args:
    task: an unfinished task.

    Returns:
        Whether it still waited for a runner. A queued task turns ``starting``
        for a moment on every try to find a free one.
    """
    return task["status"] in QUEUED and task.get("used_runner_id") is None


def note(left, task, fresh):
    """Args:
    left: takes up what the task means for the queued ones.
    task: a task.
    fresh: whether the server everybody reaches took it.
    """
    earlier = replaces(task)
    if earlier is not None:
        left.replaced.add((task["project_id"], earlier))
    number = first_number(task)
    for what in overtakes(task, fresh):
        left.overtaken[what] = max(left.overtaken.get(what, 0), number)


def joined(first, second):
    """Args:
    first: a search.
    second: a later one, or one of another project.

    Returns:
        Both as one :class:`Left`.
    """
    overtaken = dict(first.overtaken)
    for what, number in second.overtaken.items():
        overtaken[what] = max(overtaken.get(what, 0), number)
    return Left(
        {**first.queued, **second.queued},
        {**first.started, **second.started},
        first.replaced | second.replaced,
        overtaken,
        {**first.newest, **second.newest},
        first.failed | second.failed,
    )


def search(api, project_id, reach, left):
    """Args:
    api: a client of the administrator.
    project_id: the project to search.
    reach: the :class:`Reach` of the search.
    left: takes up what is found, the newest first.

    Raises:
        TimeoutError: the list is too long for the seconds of ``reach``.
    """
    if reach.seconds <= 0:
        raise TimeoutError("the projects before it took too long")
    limit = time.monotonic() + reach.seconds
    counted = datetime.now(UTC) - SURELY_COUNTED
    missing = unfinished_count(api, project_id)
    for task in tasks_newest_first(api, project_id):
        if time.monotonic() > limit:
            raise TimeoutError("its list of tasks is too long")
        fresh = created(task) >= reach.before
        unfinished = task["status"] not in FINISHED
        missing -= unfinished and created(task) < counted
        note(left, task, fresh)
        if fresh:
            continue
        left.newest.setdefault(project_id, task["id"])
        if task["id"] <= reach.end:
            return
        if unfinished:
            kind = left.queued if never_started(task) else left.started
            kind[task["id"]] = task
        if not missing:
            return


def left_in(api, project_id, reach):
    """Args:
    api: a client of the administrator.
    project_id: the project to search.
    reach: the :class:`Reach` of the search.

    Returns:
        What :func:`search` found there as a :class:`Left`. Whatever goes wrong
        in one project holds up nobody else.
    """
    left = nothing_left()
    try:
        search(api, project_id, reach, left)
    except Exception as error:
        report(f"project {project_id} was not searched to its end: {error!r}")
        left.failed.add(project_id)
    return left


def left_behind(api, newer_than, before, seconds):
    """Args:
    api: a client of the administrator.
    newer_than: the task id the search ends at for each project it names.
    before: only tasks ordered before this moment count as left behind.
    seconds: how long the search may take for one project. All together get
        SLOW_PROJECTS times as long.

    Returns:
        What it found in every project as a :class:`Left`.
    """
    left = nothing_left()
    limit = time.monotonic() + SLOW_PROJECTS * seconds
    for project in api.call("GET", "/projects"):
        number = project["id"]
        still = min(seconds, limit - time.monotonic())
        reach = Reach(newer_than.get(number, 0), before, still)
        left = joined(left, left_in(api, number, reach))
    return left


def look_again(api, task, start, left, seen):
    """Args:
    api: a client of the administrator.
    task: a queued task about to be ordered again.
    start: when the server everybody reaches started.
    left: takes up what was ordered in the project of the task meanwhile.
    seen: the highest id each project was looked through up to.
    """
    project = task["project_id"]
    end = max(seen.get(project, 0), task["id"])
    for other in tasks_newest_first(api, project):
        if other["id"] <= end:
            return
        note(left, other, created(other) >= start)
        seen[project] = max(seen.get(project, 0), other["id"])


def rounds(queued):
    """Args:
    queued: the queued tasks of every project.

    Yields:
        The oldest task of each project, then the next one of each, and so on,
        so that the long queue of one customer holds up nobody else. The age
        is the one of the first order, see
        :func:`waiting_orders.first_number`.
    """
    waiting = {}
    for task in sorted(queued, key=lambda one: (first_number(one), one["id"])):
        waiting.setdefault(task["project_id"], []).append(task)
    for turn in zip_longest(*waiting.values()):
        yield [task for task in turn if task is not None]


def obstacle(task, left, age, survey):
    """Args:
    task: a queued task.
    left: what the last server left behind.
    age: the start of this server and the hours a task may have waited then.
    survey: the survey variables of the task's template, None without one.

    Returns:
        Why the task is not ordered again, None when it is.
    """
    start, hours = age
    if (task["project_id"], task["id"]) in left.replaced:
        return "another task took its place already"
    if is_overtaken(task, left):
        return "a newer task did the same or changed the same since"
    old = start - created(task) > timedelta(hours=hours)
    if old and may_expire(task, left):
        return "it waited longer than a restart may bridge"
    if any(variable.get("type") == UNSTORED_SURVEY for variable in survey or []):
        return "it carried a secret only the last server knew"
    if all(task.get(origin) is None for origin in ORIGINS):
        return "nobody who may order it is known"
    return None


def passes(error):
    """Args:
    error: what a request ended with.

    Returns:
        Whether the next try may have more luck: only a clear refusal of the
        server ends a task for good. HTTP 400 is none: Semaphore v2.20.26
        answers it to every read its database fails at.
    """
    return not isinstance(error, ApiError) or error.status not in REFUSALS


def end(api, task, why, held):
    """Args:
    api: a client of the administrator.
    task: a task to end.
    why: the reason for the log.
    held: whether the server everybody reaches holds it. Semaphore keeps a
        waiting task it holds in its queue after a forced stop, where it holds
        up every later one, and it drops it after a plain one.
    """
    place = f"/project/{task['project_id']}/tasks/{task['id']}"
    api.call("POST", f"{place}/stop", {"force": not held})
    report(f"task {task['id']} of project {task['project_id']} is stopped: {why}")


def stop(api, task, why):
    """Args:
    api: a client of the administrator.
    task: a task no server holds; an error only reaches the log.
    why: the reason for the log.

    Returns:
        Whether the task ended.
    """
    try:
        end(api, task, why, held=False)
    except Exception as error:
        name = f"task {task['id']} of project {task['project_id']}"
        report(f"{name} stays unfinished: {error!r}")
        return False
    return True


def successors(api, task):
    """Args:
    api: a client of the administrator.
    task: a queued task.

    Yields:
        The tasks that took its place, the newest first.
    """
    for other in tasks_newest_first(api, task["project_id"]):
        if other["id"] <= task["id"]:
            return
        if replaces(other) == task["id"]:
            yield other


def withdraw(api, task, start):
    """Take back the waiting tasks that already took the place of a queued one.

    Args:
        api: a client of the administrator.
        task: the queued task.
        start: when the server everybody reaches started.

    Returns:
        Whether one of them is left, because a runner had it already. Anybody
        may write such a message, so one call stops a page of them at most.
    """
    waiting = [other for other in successors(api, task) if never_started(other)]
    for other in islice(waiting, PAGE):
        end(api, other, "its order was taken back", held=created(other) >= start)
    return any(successors(api, task))
