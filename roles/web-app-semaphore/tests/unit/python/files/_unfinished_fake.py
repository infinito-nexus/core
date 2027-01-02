"""A stand-in for the task routes of Semaphore, for the tests of its start.

Exports:
    ORDERS, TASKS, START: the modules ``waiting_orders.py``,
        ``unfinished_tasks.py`` and ``start_server.py``.
    Tasks: the stand-in.
    task, ago: a row of the task list and a moment before NOW.
    LONG_AGO: what the program knows before its first search.
"""

from __future__ import annotations

import contextlib
import sys
import unittest.mock as mock
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location

from ._semaphore_fake import PYTHON_DIR

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)
ADMIN = 1
CUSTOMER = 2
FIRST = 10
SECOND = 20
ADMIN_LOGIN = "breakglass-admin"
USERS = [
    {"id": ADMIN, "username": ADMIN_LOGIN},
    {"id": CUSTOMER, "username": "customer"},
]
PAGE = 2


def load(name, **siblings):
    """Args:
    name: a program below ``files/python``.
    siblings: the modules the server mounts beside it.

    Returns:
        The module.
    """
    spec = spec_from_file_location(f"semaphore_{name}", str(PYTHON_DIR / f"{name}.py"))
    module = module_from_spec(spec)
    needed = {"urllib.error": urllib.error, "urllib.request": urllib.request}
    with mock.patch.dict(sys.modules, needed | siblings):
        spec.loader.exec_module(module)
    return module


ORDERS = load("waiting_orders")
TASKS = load("unfinished_tasks", waiting_orders=ORDERS)
START = load("start_server", waiting_orders=ORDERS, unfinished_tasks=TASKS)
LONG_AGO = TASKS.nothing_left()


class Tasks:
    """The task routes of Semaphore, one page holding two tasks.

    Measured on 2.20.26: only the list names the runner of a task. A plain stop
    turns a waiting task ``stopping`` until its turn comes. A forced one ends it
    at once, but the server that holds it keeps it in its queue, where it holds
    up every later task. Every read its database fails at answers 400. An order
    it fails at with 500 leaves a task behind that ended as ``error`` and never
    had a runner.

    Args:
        tasks: the rows, each with an id, a project and a status.
        surveys: the survey variables by template id.
        refused: the logins that may order nothing.

    Attributes:
        fails: what every order ends with, None for a server that works.
        silent: the projects whose tasks the server never answers about.
        once: what the next request to a path ends with, by a part of the path.
        pages: how many pages of tasks it answered.
        broken: the projects the server cannot count the tasks of.
        orders: login, project and body of every order.
        blocked: the waiting tasks of the new server a forced stop left in its
            queue.
        logins: the login of every token.
    """

    def __init__(self, tasks, surveys=None, refused=()):
        self.rows = {task["id"]: dict(task) for task in tasks}
        self.surveys = surveys or {}
        self.refused = refused
        self.fails = None
        self.silent = ()
        self.once = {}
        self.pages = 0
        self.broken = ()
        self.orders = []
        self.blocked = []
        self.logins = []
        self.login = None

    @contextlib.contextmanager
    def account(self, _env, _port, login, _config):
        before, self.login = self.login, login
        self.logins.append(login)
        try:
            yield self
        finally:
            self.login = before

    def status(self, *numbers):
        return [self.rows[number]["status"] for number in numbers]

    def of(self, project):
        found = [t for t in self.rows.values() if t["project_id"] == project]
        return sorted(found, key=lambda task: -task["id"])

    def call(self, method, path, body=None):
        if path == "/projects":
            return [{"id": FIRST}, {"id": SECOND}]
        if path == "/users":
            return USERS
        return self.of_project(method, path, body)

    def of_project(self, method, path, body):
        for part in [part for part in self.once if part in path]:
            raise self.once.pop(part)
        _, _, project, kind, *rest = path.split("/")
        project = int(project)
        if kind == "stats":
            return self.stats(project)
        if kind == "templates":
            return {"survey_vars": self.surveys.get(int(rest[0]))}
        if method == "GET" and rest[0].isdigit():
            row = self.rows[int(rest[0])]
            return {key: row[key] for key in row if key != "used_runner_id"}
        if method == "GET":
            self.pages += 1
            before = int(path.partition("&before=")[2] or 10**6)
            return [dict(t) for t in self.of(project) if t["id"] < before][:PAGE]
        if rest:
            return self.stop(self.rows[int(rest[0])], body == {"force": True})
        return self.order(project, body)

    def stop(self, row, forced):
        if forced and TASKS.created(row) >= NOW:
            self.blocked.append(row["id"])
        row["status"] = "stopped" if forced else "stopping"

    def stats(self, project):
        if project in self.silent:
            raise TimeoutError("timed out")
        if project in self.broken:
            raise TASKS.ApiError("GET /stats", 400)
        return [{"count_by_status": {t["status"]: 1}} for t in self.of(project)]

    def order(self, project, body):
        if self.fails:
            self.fail(project, body, self.fails)
        if self.login in self.refused:
            raise TASKS.ApiError("POST /tasks", 403)
        self.orders.append((self.login, project, body))
        return self.take(project, body)

    def take(self, project, body, **fields):
        new = task(max(self.rows) + 1, project_id=project, **body)
        self.rows[new["id"]] = new | {"created": ago(-1)} | fields
        return new

    def fail(self, project, body, error):
        if isinstance(error, TASKS.ApiError):
            self.take(project, body, status="error")
        raise error


def ago(hours):
    """Args:
    hours: how long before :data:`NOW`.

    Returns:
        That moment as the task list writes it.
    """
    return (NOW - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def task(number, **fields):
    """Args:
    number: its id.
    fields: what differs from a task a customer ordered an hour ago.

    Returns:
        A row as the task list answers it.
    """
    row = {"project_id": FIRST, "status": "waiting", "created": ago(1)}
    owned = {"template_id": 5, "user_id": CUSTOMER, "message": ""}
    return {"id": number, **row, **owned, **fields}
