"""Decide which waiting order of a customer still runs after a restart of Semaphore.

The server mounts this file beside ``unfinished_tasks.py``. Nothing in it asks
a server: every answer comes from the tasks it is given.

Exports:
    FINISHED: the statuses of a task that ended.
    first_number: the number a task was ordered under before any restart.
    replaces: the queued task whose place another one took.
    overtakes: what an older queued task must not do any more.
    queue_of: whose later orders one holds back that cannot be ordered yet.
    may_expire: whether its age may end an order.
    is_overtaken: whether a newer task did or changed the same.
    up_to_date: a queued task with the suspension the shop named since.
    successor: the order that takes the place of a queued task.
"""

from __future__ import annotations

import json
import re

FINISHED = frozenset({"success", "error", "stopped"})
SUCCESS = "success"
ENDED = frozenset({"stopped", "stopping"})
WITHOUT_RESULT = ENDED | {"error"}
MESSAGE_LENGTH = 250
SUCCESSOR = re.compile(r"\s*\(again after a restart: task (\d+)\)\Z")
FIRST_ORDER = re.compile(r"\s*\(first ordered as task (\d+)\)\Z")
WORK = (
    "template_id",
    "playbook",
    "environment",
    "arguments",
    "git_branch",
    "build_task_id",
    "inventory_id",
    "params",
)
ORDERED = (*WORK, "schedule_id", "integration_id")
WORKSPACE = "WORKSPACE"
WORKSPACE_ACTION = "WORKSPACE_ACTION"
SUSPENDED = "WORKSPACE_SUSPENDED"
NAMED = ("WORKSPACE_MEMBER", "INVITE_KEY", SUSPENDED)
OPPOSITE = {"true": "false", "false": "true"}
MEMBERS_ACTION = "MEMBERS_ACTION"
WITHDRAWALS = frozenset({"remove", "uninvite"})
SETTLES_ACCESS = WITHDRAWALS | {"add", "invite"}
SUSPEND = ("sync", "true")
STANDS = "stands"
WAITS = "waits"


def first_number(task):
    """Args:
    task: a task.

    Returns:
        The number it was ordered under before any restart, so that an order
        keeps its place among the others however often it was ordered again.
        Its own number at most, because anybody may write a message.
    """
    message = task.get("message") or ""
    last = SUCCESSOR.search(message)
    if not last:
        return task["id"]
    first = FIRST_ORDER.search(message[: last.start()])
    return min(int((first or last).group(1)), task["id"])


def replaces(task):
    """Args:
    task: a task.

    Returns:
        The number of the task whose place it took, None for no such task and
        for one that ended before a runner got it: it was stopped, or the
        server failed in the middle of the order and left it as ``error``.
        Only the list of the API names the runner, the route of a single task
        leaves it out.
    """
    earlier = SUCCESSOR.search(task.get("message") or "")
    dead = task["status"] in WITHOUT_RESULT and task.get("used_runner_id") is None
    return int(earlier.group(1)) if earlier and not dead else None


def values_of(task):
    """Args:
    task: a task.

    Returns:
        The variables it was ordered with, empty for a task that names no
        workspace.
    """
    try:
        values = json.loads(task.get("environment") or "{}")
    except ValueError:
        return {}
    return values if isinstance(values, dict) and values.get(WORKSPACE) else {}


def place_of(task):
    """Args:
    task: a task that names a workspace.

    Returns:
        What it decides about: its project, its template and the workspace.
    """
    return task["project_id"], task["template_id"], str(values_of(task)[WORKSPACE])


def queue_of(task):
    """Args:
    task: a queued task.

    Returns:
        Its project and the workspace it names, the text ``None`` without
        one. The orders of one such queue run in their order, and one that cannot be
        ordered holds back nobody else.
    """
    return task["project_id"], str(values_of(task).get(WORKSPACE))


def work_of(task):
    """Args:
    task: a task.

    Returns:
        Its project with what it was ordered to do, the same for two equal orders.
    """
    ordered = json.dumps([task.get(key) for key in WORK], sort_keys=True)
    return task["project_id"], ordered


def decided_by(task, suspended):
    """Args:
    task: a task.
    suspended: gives the state of the workspace to look for from the one the
        task carries: its own for a newer task, the opposite for an older one.

    Returns:
        What an order of the shop decides about a workspace: the workspace
        itself, a member, an invitation, whether it is suspended. Empty for a
        task that names no workspace.
    """
    values = values_of(task)
    if not values:
        return set()
    named = {name: str(values[name]) for name in NAMED if values.get(name)}
    if SUSPENDED in named:
        named[SUSPENDED] = suspended(named[SUSPENDED])
    if values.get(WORKSPACE_ACTION):
        named[WORKSPACE_ACTION] = None
    return {(*place_of(task), *one) for one in named.items()}


def takes_back(task):
    """Args:
    task: a task.

    Returns:
        Whether it takes access back: it removes a member, recalls an
        invitation or suspends the workspace.
    """
    values = values_of(task)
    action = str(values.get(MEMBERS_ACTION))
    return action in WITHDRAWALS or (action, str(values.get(SUSPENDED))) == SUSPEND


def may_not_run_after(task):
    """Args:
    task: a queued task.

    Returns:
        What no newer task may have decided if it is still to run. An order
        about a member or an invitation runs with the newest suspension, see
        :func:`up_to_date`, so a suspension does not end it. One that takes
        access back ends only for what :func:`overtakes` marks with STANDS.
    """
    what = decided_by(task, OPPOSITE.get)
    named = {one for one in what if one[-2] != SUSPENDED}
    if str(values_of(task).get(MEMBERS_ACTION)) in WITHDRAWALS:
        return {(STANDS, *one) for one in named}
    return named or what


def decisions_of(task):
    """Args:
    task: a task.

    Returns:
        What it decides, a second time marked with STANDS when it gives or
        takes access itself.
    """
    decided = decided_by(task, str)
    if str(values_of(task).get(MEMBERS_ACTION)) in SETTLES_ACCESS:
        return decided | {(STANDS, *one) for one in decided}
    return decided


def overtakes(task, fresh):
    """Args:
    task: a task.
    fresh: whether the server everybody reaches took it.

    Returns:
        What an older queued task must not do any more: the same work, once
        this task succeeded, and what this task decides, once it ran or waits
        on the new server. An order that ran after a newer one would bring
        back what that one changed. Marked with STANDS it ends an order that
        takes access back too: only when this task gives or takes that access
        itself, and succeeded or still may. Marked with WAITS it is what this
        task decides while it waits as well, see :func:`may_expire`.
    """
    done = task["status"] == SUCCESS
    open_still = task["status"] not in FINISHED | ENDED
    found = {work_of(task)} if done else set()
    if not fresh and task.get("used_runner_id") is None:
        return found | {(WAITS, *one) for one in decisions_of(task) if open_still}
    if done or (fresh and open_still):
        return found | decisions_of(task)
    return found | decided_by(task, str)


def successor(task):
    """Args:
    task: a queued task.

    Returns:
        The order of the task that takes its place; its message names it, and
        from the second restart on the first order before it.
    """
    order = {key: task[key] for key in ORDERED if task.get(key) is not None}
    message = FIRST_ORDER.sub("", SUCCESSOR.sub("", task.get("message") or ""))
    note = f" (again after a restart: task {task['id']})"
    if first_number(task) != task["id"]:
        note = f" (first ordered as task {first_number(task)}){note}"
    order["message"] = (message[: MESSAGE_LENGTH - len(note)] + note).strip()
    return order


def up_to_date(task, left):
    """Args:
    task: a queued task.
    left: what is known of the newer ones.

    Returns:
        The task with the suspension the newest order for its workspace names,
        since every order about a member sets the suspension as well. One that
        still waits counts too: it may be too old to run itself.
    """
    values = values_of(task)
    if str(values.get(SUSPENDED)) not in OPPOSITE:
        return task
    named = {
        state: max(
            left.overtaken.get((*mark, *place_of(task), SUSPENDED, state), 0)
            for mark in ((), (WAITS,))
        )
        for state in OPPOSITE
    }
    state = max(named, key=named.get)
    if named[state] <= first_number(task) or state == values[SUSPENDED]:
        return task
    return {**task, "environment": json.dumps({**values, SUSPENDED: state})}


def is_newer(task, left, decisions):
    """Args:
    task: a queued task.
    left: what is known of the newer ones.
    decisions: what to look for there.

    Returns:
        Whether a newer task decided one of them.
    """
    number = first_number(task)
    return any(left.overtaken.get(one, 0) > number for one in decisions)


def is_overtaken(task, left):
    """Args:
    task: a queued task.
    left: what is known of the newer ones.

    Returns:
        Whether a newer task did the same or decided about the same.
    """
    return is_newer(task, left, {work_of(task), *may_not_run_after(task)})


def may_expire(task, left):
    """Args:
    task: a queued task.
    left: what is known of the newer ones.

    Returns:
        Whether its age may end it. An order that takes access back gets too
        old only when a newer one that waits as well repeats or undoes it.
    """
    waiting = {(WAITS, *one) for one in may_not_run_after(task)}
    return not takes_back(task) or is_newer(task, left, waiting)
