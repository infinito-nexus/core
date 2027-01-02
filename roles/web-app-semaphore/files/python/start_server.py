"""Start the Semaphore server and settle the tasks its last stop left unfinished.

Semaphore keeps its queue and its running tasks in memory alone. A task a stop
cuts off stays unfinished in the database for good: the job of a started one
goes on at its runner beside the next task of its template, and a queued one is
never started. This program ends the started ones on a server only this
container reaches, hands over to the server everybody reaches, and orders the
queued ones there again. Whatever goes wrong with the tasks, the server starts:
an answer nobody expected must not keep it down for every customer.

Env:
    SEMAPHORE_ADMIN: the administrator who lists and stops the tasks.
    SEMAPHORE_PORT: the port of the server everybody reaches, like ``:3000``.
    SEMAPHORE_RESTART_SERVER: the program of the image that starts the server.
    SEMAPHORE_RESTART_CONFIG: the configuration file that program writes.
    SEMAPHORE_RESTART_QUEUE_HOURS: the age up to which a queued task is
        ordered again; an older one is ended.
    SEMAPHORE_RESTART_TOKEN_NAME: the name of every token this program mints.
    SEMAPHORE_RESTART_TOKEN_MINUTES: how long such a token is valid at most.

Output:
    One line per task on standard error, with its number and project alone.
"""

from __future__ import annotations

import os
import socket
import subprocess
import tempfile
import time
import urllib.request
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

from unfinished_tasks import (
    Api,
    ApiError,
    Left,
    joined,
    left_behind,
    look_again,
    nothing_left,
    obstacle,
    passes,
    report,
    rounds,
    stop,
    withdraw,
)
from waiting_orders import FINISHED, is_overtaken, queue_of, successor, up_to_date

LOOPBACK = "127.0.0.1"
READY_DELAY = 0.2
READY_TIMEOUT = 5
CUT_OFF = "Semaphore restarted while it ran"
REFUSED = 403
SERVER_FAILED = 500
SETTLE_SECONDS = 10
TRIES = ((0, 10), (10, 30), (60, 120), (300, 300))
SETTINGS = (
    "SEMAPHORE_ADMIN",
    "SEMAPHORE_PORT",
    "SEMAPHORE_RESTART_SERVER",
    "SEMAPHORE_RESTART_CONFIG",
    "SEMAPHORE_RESTART_QUEUE_HOURS",
    "SEMAPHORE_RESTART_TOKEN_NAME",
    "SEMAPHORE_RESTART_TOKEN_MINUTES",
)


class Restart(NamedTuple):
    """Args:
    env: the environment of the container.
    port: where the server everybody reaches listens.
    start: when that server started.
    left: what the last server left behind.
    logins: the login of every account by its id.
    seen: see :func:`unfinished_tasks.look_again`.
    """

    env: dict
    port: int
    start: datetime
    left: Left
    logins: dict
    seen: dict


def root(port):
    """Args:
    port: a port of this container.

    Returns:
        The API root of the server that listens there.
    """
    return f"http://{LOOPBACK}:{port}/api"


def free_port():
    """Returns:
    A port of the loopback interface nothing listens on.
    """
    with socket.socket() as probe:
        probe.bind((LOOPBACK, 0))
        return probe.getsockname()[1]


def await_ready(port, alive):
    """Args:
    port: where the server is going to listen.
    alive: tells whether the server still runs; a migration may take long, so
        nothing but its end stops the wait.

    Returns:
        Whether the server answers.
    """
    while alive():
        try:
            with urllib.request.urlopen(f"{root(port)}/ping", timeout=READY_TIMEOUT):  # noqa: S310 - fixed loopback URL
                return True
        except OSError:
            time.sleep(READY_DELAY)
    return False


@contextmanager
def account(env, port, login, config):
    """Args:
    env: the environment of the container.
    port: where the server listens.
    login: the account to act as.
    config: the configuration file of the server.

    Yields:
        A client whose token is deleted afterwards.

    Raises:
        ApiError: REFUSED for an account that is gone, SERVER_FAILED when the
            token could not be made for another reason.
    """
    answer = subprocess.run(
        [
            *("semaphore", "user", "token", "create", "--login", login),
            *("--name", env["SEMAPHORE_RESTART_TOKEN_NAME"]),
            *("--ttl", f"{env['SEMAPHORE_RESTART_TOKEN_MINUTES']}m"),
            *("--config", str(config)),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if answer.returncode:
        gone = answer.stdout.strip().endswith(f"user with login {login} not found")
        raise ApiError("a token for an account", REFUSED if gone else SERVER_FAILED)
    api = Api(root(port), answer.stdout.split()[-1])
    try:
        yield api
    finally:
        try:
            api.call("DELETE", f"/user/tokens/{api.token[:8]}")
        except Exception as error:
            report(f"a token of this start stays until it expires: {error!r}")


def administrator(env, port):
    """Args:
    env: the environment of the container.
    port: where the server everybody reaches listens.

    Returns:
        The :func:`account` of the administrator.
    """
    config = env["SEMAPHORE_RESTART_CONFIG"]
    return account(env, port, env["SEMAPHORE_ADMIN"], config)


def replace(restart, admin, task):
    """Order a queued task again under the account that ordered it first.

    The new task waits behind every order that came in at the same moment. When
    one of them decided about the same, the new task is taken back before it
    runs, and when one of them changed the suspension, another one takes its
    place. After an error nobody knows what came in, so no new task stays.

    Args:
        restart: the :class:`Restart`; its administrator orders for a schedule
            and for an integration.
        admin: a client of the administrator.
        task: the queued task.

    Returns:
        The line for the log.

    Raises:
        ApiError: the account is gone or may not order the task any more.
    """
    login = restart.env["SEMAPHORE_ADMIN"]
    if task.get("user_id") is not None:
        login = restart.logins.get(task["user_id"])
    if login is None:
        raise ApiError("the account of a task that is gone", REFUSED)
    path = f"/project/{task['project_id']}/tasks"
    config = restart.env["SEMAPHORE_RESTART_CONFIG"]
    ordered = None
    try:
        while (order := successor(up_to_date(task, restart.left))) != ordered:
            if ordered:
                withdraw(admin, task, restart.start)
            ordered = order
            with account(restart.env, restart.port, login, config) as owner:
                new = owner.call("POST", path, order)
            look_again(admin, task, restart.start, restart.left, restart.seen)
            if is_overtaken(task, restart.left):
                withdraw(admin, task, restart.start)
                return "a newer task came in at the same moment"
    except Exception:
        withdraw(admin, task, restart.start)
        raise
    return f"task {new['id']} takes its place"


def cut_off(admin, started):
    """Args:
    admin: a client of the administrator.
    started: the started tasks the last server left behind, by their id.

    Returns:
        Those that could not be stopped, for the next try.
    """
    return {
        number: task
        for number, task in started.items()
        if not stop(admin, task, CUT_OFF)
    }


def settle_queued(restart, admin, task):
    """Args:
    restart: the :class:`Restart`.
    admin: a client of the administrator.
    task: a queued task, which another one replaces or which just ends.

    Returns:
        Whether it is settled; otherwise it waits as it did, also when another
        one took its place and only its end failed.
    """
    tasks = f"/project/{task['project_id']}/tasks"
    template = f"/project/{task['project_id']}/templates/{task['template_id']}"
    age = restart.start, int(restart.env["SEMAPHORE_RESTART_QUEUE_HOURS"])
    try:
        if admin.call("GET", f"{tasks}/{task['id']}")["status"] in FINISHED:
            return True
        look_again(admin, task, restart.start, restart.left, restart.seen)
        place = task["project_id"], task["id"]
        replaced = restart.left.replaced
        if place in replaced and not withdraw(admin, task, restart.start):
            replaced.remove(place)
        survey = admin.call("GET", template).get("survey_vars")
        why = obstacle(task, restart.left, age, survey) or replace(restart, admin, task)
    except Exception as error:
        why = f"it could not be ordered again: {error!r}"
        if passes(error):
            report(f"task {task['id']} still waits: {why}")
            return False
    return stop(admin, task, why)


def search_again(env, port, left, start, seconds):
    """Args:
    env: the environment of the container.
    port: where the server everybody reaches listens.
    left: what the last server left behind, as far as it is known.
    start: when this server started.
    seconds: how long the search may take for one project.

    Returns:
        The :class:`Restart`; its started tasks are those that could not be
        stopped. A project not searched to its end is searched anew, and until
        then none of its queued tasks counts, so that no order runs before an
        older one.
    """
    ends = {one: end for one, end in left.newest.items() if one not in left.failed}
    with administrator(env, port) as admin:
        late = left_behind(admin, ends, start, seconds)
        found = joined(left, late)
        started = cut_off(admin, found.started)
        logins = {user["id"]: user["username"] for user in admin.call("GET", "/users")}
    queued = {
        number: task
        for number, task in found.queued.items()
        if task["project_id"] not in late.failed
    }
    found = found._replace(queued=queued, started=started, failed=late.failed)
    return Restart(env, port, start, found, logins, dict(found.newest))


def order_again(restart):
    """Args:
    restart: the :class:`Restart`.

    Returns:
        Whether every task is settled. A queued one that is not holds back
        the later ones of its :func:`waiting_orders.queue_of`.
    """
    env, port, left = restart.env, restart.port, restart.left
    held = set()
    for turn in rounds(left.queued.values()):
        ready = [task for task in turn if queue_of(task) not in held]
        if not ready:
            continue
        with administrator(env, port) as admin:
            for task in ready:
                if not settle_queued(restart, admin, task):
                    held.add(queue_of(task))
    return not (held or left.failed or left.started)


def order_patiently(env, port, left, start):
    """Args:
    env: the environment of the container.
    port: where the server everybody reaches listens.
    left: what the last server left behind, as far as it is known.
    start: when this server started.
    """
    for pause, seconds in TRIES:
        time.sleep(pause)
        try:
            if order_again(search_again(env, port, left, start, seconds)):
                return
        except Exception as error:
            report(f"the queued tasks still wait: {error!r}")
        left = nothing_left()
    report("what is still queued waits for the next start")


def settle(env, folder):
    """End the started tasks on a server only this container reaches.

    Args:
        env: the environment of the container.
        folder: where that server writes its configuration.

    Returns:
        What the last server left behind; its started tasks are those that
        could not be stopped.

    Raises:
        SystemExit: the server ended by itself, for example without a database.
    """
    port = free_port()
    own = {
        **env,
        "SEMAPHORE_CONFIG_PATH": str(folder),
        "SEMAPHORE_INTERFACE": LOOPBACK,
        "SEMAPHORE_PORT": f":{port}",
    }
    server = subprocess.Popen([env["SEMAPHORE_RESTART_SERVER"]], env=own)
    try:
        if not await_ready(port, lambda: server.poll() is None):
            raise SystemExit(server.returncode or 1)
        config = Path(folder, Path(env["SEMAPHORE_RESTART_CONFIG"]).name)
        with account(env, port, env["SEMAPHORE_ADMIN"], config) as admin:
            left = left_behind(admin, {}, datetime.now(UTC), SETTLE_SECONDS)
            return left._replace(started=cut_off(admin, left.started))
    finally:
        server.terminate()
        server.wait()


def detached():
    """Split off a process that belongs to the init of the container.

    Returns:
        True in the new process, False in this one, which the server replaces
        and which would never collect a child of its own.
    """
    child = os.fork()
    if child:
        os.waitpid(child, 0)
        return False
    if os.fork():
        os._exit(0)
    return True


def main(env):
    """Args:
    env: the environment of the container.
    """
    missing = [name for name in SETTINGS if not env.get(name)]
    if missing:
        raise SystemExit(f"start_server.py: unset: {', '.join(missing)}")
    left = nothing_left()
    try:
        with tempfile.TemporaryDirectory() as folder:
            left = settle(env, folder)
    except Exception as error:
        report(f"the started tasks stay unfinished: {error!r}")
    start = datetime.now(UTC)
    port = int(env["SEMAPHORE_PORT"].rsplit(":", 1)[-1])
    server = Path(f"/proc/{os.getpid()}")
    if not detached():
        program = env["SEMAPHORE_RESTART_SERVER"]
        os.execve(program, [program], env)  # noqa: S606 - the image's own start program, named by the role
    if await_ready(port, server.exists):
        order_patiently(env, port, left, start)


if __name__ == "__main__":
    main(dict(os.environ))
