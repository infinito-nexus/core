# covers: roles/web-app-semaphore/files/python/start_server.py roles/web-app-semaphore/files/python/unfinished_tasks.py roles/web-app-semaphore/files/python/waiting_orders.py
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import unittest
import unittest.mock as mock

from ._unfinished_fake import (
    ADMIN_LOGIN,
    FIRST,
    LONG_AGO,
    NOW,
    ORDERS,
    SECOND,
    START,
    TASKS,
    Tasks,
    ago,
    task,
)

PROGRAM = "/usr/local/bin/server-wrapper"
SECONDS = 10
SYNC = {"WORKSPACE": "a", "WORKSPACE_SUSPENDED": "false"}
BOB = {**SYNC, "WORKSPACE_MEMBER": "bob", "WORKSPACE_ROLE": "Owner"}
KEY = {**SYNC, "INVITE_KEY": "key", "MEMBERS_ACTION": "invite"}
REMOVE = {**SYNC, "WORKSPACE_MEMBER": "bob", "MEMBERS_ACTION": "remove"}
UNINVITE = {**KEY, "MEMBERS_ACTION": "uninvite"}
SUSPENDED = {"WORKSPACE": "a", "WORKSPACE_SUSPENDED": "true"}
SUSPEND = {**SUSPENDED, "MEMBERS_ACTION": "sync"}
RESUME = {**SYNC, "MEMBERS_ACTION": "sync"}
ENV = {
    "SEMAPHORE_ADMIN": ADMIN_LOGIN,
    "SEMAPHORE_PORT": ":3000",
    "SEMAPHORE_RESTART_SERVER": PROGRAM,
    "SEMAPHORE_RESTART_CONFIG": "/etc/semaphore/config.json",
    "SEMAPHORE_RESTART_QUEUE_HOURS": "24",
    "SEMAPHORE_RESTART_TOKEN_NAME": "deploy",
    "SEMAPHORE_RESTART_TOKEN_MINUTES": "30",
}


def order_again(server, left=LONG_AGO, tries=1):
    """Args:
    server: the :class:`Tasks` a stop left behind.
    left: what the search before the start of the server found.
    tries: how often the program tries.

    Returns:
        What the program printed.
    """
    log = io.StringIO()
    with (
        mock.patch.object(START, "account", server.account),
        mock.patch.object(START, "TRIES", ((0, SECONDS),) * tries),
        contextlib.redirect_stderr(log),
    ):
        START.order_patiently(ENV, 3000, left, NOW)
    if server.blocked:
        raise AssertionError(f"in front of every later task: {server.blocked}")
    return log.getvalue()


def ordered(server):
    """Args:
    server: the :class:`Tasks` some tasks were ordered again on.

    Returns:
        The id of the task each order replaces, in their order.
    """
    messages = [body["message"] for _, _, body in server.orders]
    return [int(ORDERS.SUCCESSOR.search(message).group(1)) for message in messages]


class TestOrderAgain(unittest.TestCase):
    def test_a_task_is_ordered_by_the_one_who_ordered_it_first(self):
        server = Tasks([task(1), task(2, user_id=None, schedule_id=3)])
        order_again(server)
        logins = [login for login, _, _ in server.orders]
        self.assertEqual(logins, ["customer", ADMIN_LOGIN])

    def test_the_order_of_an_integration_is_kept(self):
        server = Tasks([task(1, user_id=None, integration_id=4)])
        order_again(server)
        self.assertEqual(server.orders[0][2]["integration_id"], 4)

    def test_the_queue_of_one_customer_holds_up_no_other(self):
        server = Tasks([task(3), task(2), task(1), task(4, project_id=SECOND)])
        order_again(server)
        self.assertEqual(ordered(server), [1, 4, 2, 3])

    def test_no_token_has_to_last_for_the_queue_of_one_customer(self):
        server = Tasks([task(number) for number in range(1, 6)])
        order_again(server)
        self.assertGreater(server.logins.count(ADMIN_LOGIN), 5)

    def test_what_came_after_the_first_search_is_settled_too(self):
        server = Tasks([task(1)])
        left = TASKS.left_behind(server, {}, NOW, SECONDS)
        server.rows[2] = task(2)
        server.rows[3] = task(3, status="running")
        order_again(server, left)
        self.assertEqual(ordered(server), [1, 2])
        self.assertEqual(server.status(1, 2, 3), ["stopped"] * 3)

    def test_a_task_of_the_new_server_is_left_alone(self):
        own = task(1, status="running", created=ago(-1)), task(2, created=ago(-1))
        server = Tasks(own)
        order_again(server)
        self.assertEqual(
            (server.orders, server.status(1, 2)), ([], ["running", "waiting"])
        )

    def test_a_task_ordered_again_before_is_only_ended(self):
        again = ORDERS.successor(task(1))["message"]
        ran = {"used_runner_id": 7, "message": again}
        for found in ("success", "error"):
            server = Tasks([task(1), task(2, status=found, **ran)])
            order_again(server)
            with self.subTest(found=found):
                self.assertEqual((server.orders, server.status(1)), ([], ["stopped"]))

    def test_a_failed_order_that_left_a_dead_task_is_given_again(self):
        for values in (REMOVE, UNINVITE, SUSPEND, {}):
            for status in (400, 500):
                server = FailsOnce([task(1, environment=json.dumps(values))])
                server.failure = status
                order_again(server, tries=2)
                with self.subTest(values=values, status=status):
                    self.assertEqual(ordered(server), [1])
                    self.assertEqual(
                        server.status(1, 2, 3), ["stopped", "error", "waiting"]
                    )

    def test_a_message_of_another_customer_ends_no_task(self):
        planted = ORDERS.successor(task(1))["message"]
        running = task(2, project_id=SECOND, status="running")
        forged = task(3, project_id=SECOND, status="success", message=planted)
        server = Tasks([task(1), running, forged])
        order_again(server)
        self.assertEqual([project for _, project, _ in server.orders], [FIRST])

    def test_what_a_newer_task_has_done_is_not_done_again(self):
        work = {"environment": '{"WORKSPACE":"a"}'}
        server = Tasks([task(1, **work), task(2, status="success", **work)])
        self.assertIn("a newer task did the same", order_again(server))
        self.assertEqual((server.orders, server.status(1)), ([], ["stopped"]))

    def test_a_task_its_owner_stopped_in_the_meantime_is_not_ordered(self):
        server = Tasks([task(1)])
        left = TASKS.left_behind(server, {}, NOW, SECONDS)
        server.rows[1]["status"] = "stopped"
        order_again(server, left)
        self.assertEqual(server.orders, [])

    def test_a_newer_task_that_did_something_else_takes_no_place(self):
        work = {"environment": '{"WORKSPACE":"a"}'}
        for newer in (
            {"status": "success", "environment": '{"WORKSPACE":"b"}'},
            {"status": "success", "template_id": 6, **work},
            {"status": "success", "project_id": SECOND, **work},
            {"status": "error", **work},
        ):
            server = Tasks([task(1, **work), task(2, **newer)])
            order_again(server)
            with self.subTest(newer=newer):
                self.assertEqual(ordered(server), [1])

    def test_what_may_not_run_again_is_ended_with_its_reason(self):
        secret = {5: [{"name": "KEY", "type": "secret"}]}
        for reason, server in (
            ("waited longer", Tasks([task(1, created=ago(25))])),
            ("a secret", Tasks([task(1)], surveys=secret)),
            ("nobody", Tasks([task(1, user_id=None)])),
            ("that is gone", Tasks([task(1, user_id=99)])),
            ("HTTP 403", Tasks([task(1)], refused=("customer",))),
        ):
            with self.subTest(reason=reason):
                self.assertIn(reason, order_again(server))
                self.assertEqual((server.orders, server.status(1)), ([], ["stopped"]))

    def test_a_server_that_fails_for_a_moment_loses_no_waiting_task(self):
        for failure in (TimeoutError("timed out"), TASKS.ApiError("POST /tasks", 500)):
            with self.subTest(failure=failure):
                server = Tasks([task(1), task(2)])
                server.fails = failure
                self.assertIn("waits for the next start", order_again(server, tries=3))
                self.assertEqual(server.status(1, 2), ["waiting", "waiting"])
                server.fails = None
                order_again(server)
                self.assertEqual(ordered(server), [1, 2])

    def test_a_project_that_does_not_answer_holds_up_no_other(self):
        server = Tasks([task(1), task(2, project_id=SECOND)])
        server.silent = (FIRST,)
        order_again(server)
        self.assertEqual((ordered(server), server.status(1)), ([2], ["waiting"]))

    def test_a_project_seen_in_part_waits_for_its_oldest_task(self):
        server = Tasks([task(1), task(2), task(3)])
        server.once = {"&before=": TimeoutError("timed out")}
        order_again(server)
        self.assertEqual(server.orders, [])
        order_again(server)
        self.assertEqual(ordered(server), [1, 2, 3])

    def test_what_the_search_before_the_start_missed_is_found_after_it(self):
        running = task(1, status="running", used_runner_id=7)
        server = Tasks([running, *(task(number) for number in (2, 3, 4, 5))])
        server.once = {"&before=": TimeoutError("timed out")}
        with contextlib.redirect_stderr(io.StringIO()):
            left = TASKS.left_behind(server, {}, NOW, SECONDS)
        self.assertEqual((list(left.queued), left.failed), ([5, 4], {FIRST}))
        order_again(server, left)
        self.assertEqual(ordered(server), [2, 3, 4, 5])
        self.assertEqual(server.status(1), ["stopped"])

    def test_a_database_that_fails_at_one_read_loses_no_waiting_task(self):
        orders = (REMOVE, UNINVITE)
        for read in ("/stats", "/last", "/tasks/1", "/templates/"):
            rows = [task(n, environment=json.dumps(o)) for n, o in enumerate(orders, 1)]
            server = Tasks(rows)
            server.once = {read: TASKS.ApiError(read, 400)}
            order_again(server, tries=2)
            with self.subTest(read=read):
                self.assertEqual((ordered(server), server.once), ([1, 2], {}))

    def test_a_started_task_that_could_not_be_stopped_is_stopped_later(self):
        rows = task(1, status="running", used_runner_id=7), task(2)
        for tries, status in ((1, "running"), (2, "stopped")):
            server = Tasks(rows)
            server.once = {"/tasks/1/stop": TimeoutError("timed out")}
            order_again(server, tries=tries)
            with self.subTest(tries=tries):
                self.assertEqual(server.status(1), [status])
                self.assertEqual(ordered(server), [2])

    def test_a_replaced_task_that_could_not_be_stopped_is_stopped_later(self):
        for tries, found in ((1, ["waiting"] * 2), (2, ["stopped", "stopping"])):
            server = Tasks([task(1, environment=json.dumps(REMOVE))])
            server.once = {"/tasks/1/stop": TimeoutError("timed out")}
            order_again(server, tries=tries)
            with self.subTest(tries=tries):
                self.assertEqual(server.status(1, 2), found)

    def test_an_order_that_always_fails_holds_back_its_workspace_alone(self):
        other = {**REMOVE, "WORKSPACE": "b"}
        orders = (REMOVE, other, UNINVITE, {})
        rows = [task(n, environment=json.dumps(o)) for n, o in enumerate(orders, 1)]
        server = NeverFirst(rows)
        self.assertIn("waits for the next start", order_again(server, tries=3))
        self.assertEqual(ordered(server), [2, 4])
        self.assertEqual(server.status(1, 3), ["waiting", "waiting"])

    def test_an_order_that_failed_keeps_its_place_and_is_tried_again(self):
        server = FailsOnce([task(1), task(2), task(3, project_id=SECOND)])
        order_again(server)
        self.assertEqual((ordered(server), server.status(2)), ([3], ["waiting"]))
        server = FailsOnce([task(1), task(2), task(3, project_id=SECOND)])
        order_again(server, tries=2)
        self.assertEqual(ordered(server), [3, 1, 2])

    def test_no_order_that_takes_access_back_gets_too_old(self):
        again = dict.fromkeys(("remove", "uninvite", "suspend"), True)
        for name, values in (
            ("remove", REMOVE),
            ("uninvite", UNINVITE),
            ("suspend", SUSPEND),
            ("resume", RESUME),
            ("list", {**SUSPENDED, "MEMBERS_ACTION": "list"}),
            ("add", {**BOB, **SUSPENDED, "MEMBERS_ACTION": "add"}),
            ("invite", {**KEY, **SUSPENDED}),
            ("destroy", {**SUSPENDED, "WORKSPACE_ACTION": "destroy"}),
            ("other", {}),
        ):
            old = task(1, created=ago(25), environment=json.dumps(values))
            server = Tasks([old])
            order_again(server)
            with self.subTest(name=name):
                self.assertEqual(ordered(server) == [1], again.get(name, False))
                self.assertEqual(server.status(1), ["stopped"])

    def test_only_a_newer_order_about_the_same_ends_an_old_one_that_takes_back(self):
        add, role = ({**BOB, "MEMBERS_ACTION": one} for one in ("add", "role"))
        ran = {"status": "success", "used_runner_id": 7}
        failed = {**ran, "status": "error"}
        taken_back = {"status": "stopped"}
        for old, newer, hours, fields, found in (
            (SUSPEND, RESUME, 28, {}, []),
            (SUSPEND, RESUME, 20, {}, [2]),
            (SUSPEND, role, 28, {}, []),
            (REMOVE, add, 28, {}, []),
            (REMOVE, add, 20, {}, [2]),
            (REMOVE, add, 28, failed, [1]),
            (REMOVE, add, 28, taken_back, [1]),
            (REMOVE, role, 28, {}, [1]),
            (REMOVE, role, 2, ran, [1]),
            (REMOVE, add, 2, ran, []),
            (REMOVE, REMOVE, 28, {}, [2]),
            (REMOVE, {**add, "WORKSPACE_MEMBER": "carol"}, 28, {}, [1]),
            (REMOVE, {**add, "WORKSPACE": "b"}, 28, {}, [1]),
            (REMOVE, SUSPEND, 28, {}, [1, 2]),
            (UNINVITE, KEY, 28, {}, []),
        ):
            first = task(1, created=ago(30), environment=json.dumps(old))
            row = {"created": ago(hours), "environment": json.dumps(newer)}
            server = Tasks([first, task(2, **row, **fields)])
            order_again(server)
            with self.subTest(old=old, newer=newer, hours=hours, fields=fields):
                self.assertEqual(ordered(server), found)

    def test_an_old_order_carries_no_suspension_the_shop_ended_since(self):
        for old, newer, suspended in (
            ({**REMOVE, **SUSPENDED}, RESUME, "false"),
            (REMOVE, SUSPEND, "true"),
        ):
            first = task(1, created=ago(30), environment=json.dumps(old))
            row = {"created": ago(28), "environment": json.dumps(newer)}
            server = Tasks([first, task(2, **row)])
            order_again(server)
            with self.subTest(old=old, newer=newer):
                environment = json.loads(server.orders[0][2]["environment"])
                self.assertEqual(environment["WORKSPACE_MEMBER"], "bob")
                self.assertEqual(environment["WORKSPACE_SUSPENDED"], suspended)

    def test_the_log_shows_no_value_of_a_task(self):
        server = Tasks([task(1, environment='{"A":"hidden"}', message="hidden")])
        self.assertNotIn("hidden", order_again(server))


class TestAnOlderOrderOfTheShop(unittest.TestCase):
    def left(self, old, newer, **fields):
        """Args:
            old: what the queued order carries.
            newer: what the order carries the new server took.
            fields: what else differs in the newer one.

        Returns:
            Whether the queued order is ordered again.
        """
        row = {"created": ago(-0.01), "environment": json.dumps(newer), **fields}
        server = Tasks([task(1, environment=json.dumps(old)), task(2, **row)])
        order_again(server)
        return ordered(server) == [1]

    def test_it_never_runs_after_a_newer_one_that_decided_the_same(self):
        for old, newer in (
            (BOB, {**BOB, "WORKSPACE_ROLE": "Viewer"}),
            (KEY, {**KEY, "MEMBERS_ACTION": "uninvite"}),
            (SYNC, SUSPENDED),
            (
                {"WORKSPACE": "a", "WORKSPACE_ACTION": "apply"},
                {"WORKSPACE": "a", "WORKSPACE_ACTION": "destroy"},
            ),
        ):
            with self.subTest(old=old, newer=newer):
                self.assertFalse(self.left(old, newer))

    def test_it_is_not_lost_when_the_newer_one_decided_something_else(self):
        for old, newer, fields in (
            (BOB, {**BOB, "WORKSPACE_MEMBER": "carol"}, {}),
            (BOB, {**BOB, "WORKSPACE": "b"}, {}),
            (BOB, {**BOB, "WORKSPACE_ROLE": "Viewer"}, {"template_id": 6}),
            (
                BOB,
                {**BOB, "WORKSPACE_ROLE": "Viewer"},
                {"project_id": SECOND},
            ),
            (BOB, SYNC, {}),
            (BOB, ["no", "object"], {}),
        ):
            with self.subTest(newer=newer, fields=fields):
                self.assertTrue(self.left(old, newer, **fields))

    def test_two_queued_orders_about_one_member_both_run_in_their_order(self):
        roles = [{**BOB, "WORKSPACE_ROLE": role} for role in ("Owner", "Viewer")]
        rows = [task(n, environment=json.dumps(r)) for n, r in enumerate(roles, 1)]
        server = Tasks(rows)
        order_again(server)
        self.assertEqual(ordered(server), [1, 2])

    def test_an_order_that_ran_after_the_search_counts_too(self):
        class Busy(Tasks):
            def call(self, method, path, body=None):
                if path == "/users":
                    row = {"created": ago(-1), "status": "success"}
                    self.rows[9] = task(9, environment=viewer, **row)
                return super().call(method, path, body)

        viewer = json.dumps({**BOB, "WORKSPACE_ROLE": "Viewer"})
        server = Busy([task(1, environment=json.dumps(BOB))])
        order_again(server)
        self.assertEqual((server.orders, server.status(1)), ([], ["stopped"]))

    def test_an_order_the_shop_gives_at_the_same_moment_counts_as_well(self):
        class Busy(Tasks):
            def order(self, project, body):
                self.rows[8] = task(8, created=ago(-1), environment=json.dumps(newer))
                return super().order(project, body)

        for newer, left in (
            ({**BOB, "WORKSPACE_ROLE": "Viewer"}, "stopping"),
            ({**BOB, "WORKSPACE_MEMBER": "carol"}, "waiting"),
        ):
            server = Busy([task(1, environment=json.dumps(BOB))])
            order_again(server)
            with self.subTest(newer=newer):
                self.assertEqual(server.status(1, 8, 9), ["stopped", "waiting", left])
                self.assertEqual(len(server.orders), 1)

    def test_only_a_newer_one_that_stands_ends_it(self):
        ran = {"used_runner_id": 7}
        for old, newer in (
            (REMOVE, {**BOB, "MEMBERS_ACTION": "add"}),
            (UNINVITE, KEY),
        ):
            for fields, runs in (
                ({"status": "error", **ran}, True),
                ({"status": "stopped", **ran}, True),
                ({"status": "success", **ran}, False),
                ({"status": "running", **ran}, False),
                ({"status": "running", "created": ago(1), **ran}, True),
                ({"status": "stopping"}, True),
                ({}, False),
            ):
                with self.subTest(old=old, fields=fields):
                    self.assertEqual(self.left(old, newer, **fields), runs)

    def test_a_newer_role_never_ends_one_that_takes_access_back(self):
        role = {**BOB, "WORKSPACE_ROLE": "Viewer", "MEMBERS_ACTION": "role"}
        for fields in ({}, {"status": "success", "used_runner_id": 7}):
            with self.subTest(fields=fields):
                self.assertTrue(self.left(REMOVE, role, **fields))

    def test_an_order_whose_action_is_no_word_is_settled_too(self):
        for name in ("MEMBERS_ACTION", "WORKSPACE_SUSPENDED"):
            with self.subTest(name=name):
                self.assertTrue(self.left({**REMOVE, name: []}, {}))

    def test_a_refused_one_still_ends_an_older_one_that_gives_access(self):
        add = {**BOB, "MEMBERS_ACTION": "add"}
        self.assertFalse(self.left(add, REMOVE, status="error"))

    def test_it_runs_with_the_suspension_the_shop_named_last(self):
        for old in (REMOVE, UNINVITE, BOB, KEY, {**BOB, "MEMBERS_ACTION": "role"}):
            for action in ("sync", "list"):
                newer = {**SUSPENDED, "MEMBERS_ACTION": action}
                row = {"created": ago(-0.01), "environment": json.dumps(newer)}
                server = Tasks([task(1, environment=json.dumps(old)), task(2, **row)])
                order_again(server)
                with self.subTest(old=old, action=action):
                    (environment,) = [body["environment"] for *_, body in server.orders]
                    self.assertEqual(json.loads(environment), {**old, **SUSPENDED})

    def test_a_suspension_at_the_same_moment_is_taken_over_too(self):
        for old in (REMOVE, BOB, KEY):
            server = Interrupted([task(1, environment=json.dumps(old))], SUSPENDED)
            order_again(server)
            with self.subTest(old=old):
                self.assertEqual(
                    server.status(1, 8, 9, 10),
                    ["stopped", "waiting", "stopping", "waiting"],
                )
                self.assertEqual(
                    json.loads(server.rows[10]["environment"]), {**old, **SUSPENDED}
                )


class Interrupted(Tasks):
    """The server takes a newer order just before the first one of the program.

    Args:
        tasks: see :class:`Tasks`.
        newer: what that order carries, None for no such order.
        fails: what goes wrong once: ``lost`` the answer to the first order,
            ``look`` the first look at the tasks after it, ``second`` the
            second order.
        started: whether a runner takes the first order at once.
    """

    def __init__(self, tasks, newer, fails=None, started=False):
        super().__init__(tasks)
        self.newer = newer
        self.failure = fails
        self.started = started

    def broke(self, what):
        if self.failure == what:
            self.failure = None
            raise TimeoutError("timed out")

    def call(self, method, path, body=None):
        if self.orders and "/tasks/last" in path:
            self.broke("look")
        return super().call(method, path, body)

    def order(self, project, body):
        if self.orders:
            self.broke("second")
            return super().order(project, body)
        if self.newer:
            row = {"created": ago(-1), "environment": json.dumps(self.newer)}
            self.rows[8] = task(8, **row)
        new = super().order(project, body)
        if self.started:
            self.rows[new["id"]] |= {"status": "running", "used_runner_id": 7}
        self.broke("lost")
        return new


class TestAnErrorWhileAnOrderIsReplaced(unittest.TestCase):
    def runs(self, old, newer, server=Interrupted, **how):
        """Args:
            old: what the queued order carries.
            newer: what the shop orders at the same moment.
            server: the :class:`Interrupted` to ask.
            how: see there.

        Returns:
            What the tasks carry that took the place of the queued one and
            that nobody stopped.
        """
        server = server([task(1, environment=json.dumps(old))], newer, **how)
        order_again(server, tries=2)
        self.assertEqual(server.status(1), ["stopped"])
        return [
            json.loads(row["environment"])
            for row in server.rows.values()
            if ORDERS.SUCCESSOR.search(row["message"])
            and row["status"] not in {"stopped", "stopping"}
        ]

    def test_it_runs_once_with_the_newest_suspension(self):
        for fails in ("lost", "look", "second"):
            with self.subTest(fails=fails):
                found = self.runs(REMOVE, SUSPENDED, fails=fails)
                self.assertEqual(found, [{**REMOVE, **SUSPENDED}])

    def test_it_never_brings_back_what_a_newer_one_took(self):
        for old, newer in ((KEY, UNINVITE), (BOB, REMOVE)):
            for fails in ("lost", "look"):
                with self.subTest(old=old, fails=fails):
                    self.assertEqual(self.runs(old, newer, fails=fails), [])

    def test_what_a_runner_took_is_not_ordered_twice(self):
        for fails in ("lost", "look"):
            with self.subTest(fails=fails):
                self.assertEqual(self.runs(BOB, None, fails=fails, started=True), [BOB])

    def test_no_order_of_an_interrupted_try_waits_for_the_next_one(self):
        for fails in ("lost", "look"):
            server = Interrupted([task(1)], None, fails=fails)
            order_again(server)
            with self.subTest(fails=fails):
                self.assertEqual(server.status(1, 2), ["waiting", "stopping"])

    def interrupted(self, old, newer):
        """Args:
            old: what the queued order carries.
            newer: what the shop ordered at the same moment.

        Returns:
            The :class:`Tasks` of a try that ended before it could look: its
            order still waits.
        """
        again = ORDERS.successor(task(1, environment=json.dumps(old)))
        rows = (
            task(1, environment=json.dumps(old)),
            task(8, created=ago(-1), environment=json.dumps(newer)),
            task(9, created=ago(-1), **again),
        )
        return Tasks(rows)

    def test_the_next_try_ends_what_the_last_one_left_waiting(self):
        server = self.interrupted(KEY, UNINVITE)
        order_again(server)
        self.assertEqual(server.orders, [])
        self.assertEqual(server.status(1, 9), ["stopped", "stopping"])

    def test_the_next_try_orders_again_what_it_ended(self):
        server = self.interrupted(REMOVE, SUSPENDED)
        order_again(server)
        ((_, _, body),) = server.orders
        self.assertEqual(json.loads(body["environment"]), {**REMOVE, **SUSPENDED})
        self.assertEqual(server.status(1, 9, 10), ["stopped", "stopping", "waiting"])

    def test_the_next_try_ends_what_waits_on_no_server_at_once(self):
        old = task(1, environment=json.dumps(BOB))
        server = Tasks([old, task(2, **ORDERS.successor(old))])
        order_again(server)
        self.assertEqual(server.status(1, 2, 3), ["stopped", "stopped", "waiting"])
        self.assertEqual(len(server.orders), 1)

    def test_an_older_message_that_names_a_later_order_loses_nothing(self):
        forged = ORDERS.successor(task(5))["message"]
        ran = {"status": "success", "used_runner_id": 7}
        other = task(2, template_id=6, message=forged, **ran)
        server = Tasks([task(1), other, task(5)])
        order_again(server)
        self.assertEqual(ordered(server), [1, 5])

    def test_an_order_that_cannot_be_taken_back_is_not_settled(self):
        class Deaf(Interrupted):
            def stop(self, row, forced):
                if not forced:
                    self.broke("stop")
                return super().stop(row, forced)

        for old, newer, found in (
            (KEY, UNINVITE, []),
            (REMOVE, SUSPENDED, [{**REMOVE, **SUSPENDED}]),
        ):
            with self.subTest(old=old):
                self.assertEqual(self.runs(old, newer, Deaf, fails="stop"), found)

    def test_a_flood_of_forged_messages_costs_a_page_of_stops(self):
        class Counted(Tasks):
            stops = 0

            def stop(self, row, forced):
                self.stops += 1
                return super().stop(row, forced)

        old = task(1)
        again = ORDERS.successor(old)
        rows = [task(number, **again) for number in range(2, 3 * TASKS.PAGE)]
        server = Counted([old, *rows])
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(TASKS.withdraw(server, old, NOW))
        self.assertEqual(server.stops, TASKS.PAGE)

    def test_the_next_try_leaves_what_a_runner_takes_meanwhile(self):
        server = self.interrupted(REMOVE, SUSPENDED)

        def call(method, path, body=None):
            if path.endswith("/9/stop"):
                server.rows[9]["used_runner_id"] = 7
            return Tasks.call(server, method, path, body)

        with mock.patch.object(server, "call", call):
            order_again(server)
        self.assertEqual((server.orders, server.status(1)), ([], ["stopped"]))

    def test_what_a_runner_took_at_the_last_moment_is_not_ordered_twice(self):
        class Late(Interrupted):
            def call(self, method, path, body=None):
                if path.endswith("/2/stop"):
                    self.rows[2]["used_runner_id"] = 7
                return super().call(method, path, body)

        server = Late([task(1, environment=json.dumps(BOB))], None, fails="look")
        order_again(server, tries=2)
        self.assertEqual((len(server.orders), server.status(1)), (1, ["stopped"]))


class TestTheNextRestart(unittest.TestCase):
    def test_an_order_keeps_its_place_before_the_ones_that_were_younger(self):
        again = ORDERS.successor(task(1))["message"]
        server = Tasks([task(1, status="stopped"), task(2), task(3, message=again)])
        order_again(server)
        self.assertEqual(ordered(server), [3, 2])

    def test_an_order_keeps_its_place_over_many_restarts(self):
        rows = {}
        for number, before in ((3, 1), (5, 2), (6, 3)):
            old = rows.get(before, task(before))
            rows[number] = task(number, message=ORDERS.successor(old)["message"])
        server = Tasks([task(4), rows[5], rows[6]])
        order_again(server)
        self.assertEqual(ordered(server), [6, 5, 4])

    def test_a_newer_order_counts_under_its_first_number_too(self):
        remove = task(1, environment=json.dumps(REMOVE))
        sync = task(2, environment=json.dumps(SUSPENDED))
        ran = {"status": "success", "used_runner_id": 7}
        third, fourth = (ORDERS.successor(old) for old in (remove, sync))
        server = Tasks([task(3, **third), task(4, **fourth, **ran)])
        order_again(server)
        ((_, _, body),) = server.orders
        self.assertEqual(json.loads(body["environment"]), {**REMOVE, **SUSPENDED})

    def test_an_order_between_its_first_and_its_last_number_is_newer(self):
        old = task(1, environment=json.dumps(KEY))
        ran = {"status": "success", "used_runner_id": 7}
        newer = task(3, environment=json.dumps(UNINVITE), **ran)
        server = Tasks([task(2), newer, task(5, **ORDERS.successor(old))])
        order_again(server)
        self.assertEqual(ordered(server), [2])

    def test_a_first_number_nobody_can_have_moves_no_task(self):
        forged = "(first ordered as task 99) (again after a restart: task 1)"
        server = Tasks([task(3, message=forged), task(4)])
        order_again(server)
        self.assertEqual(ordered(server), [3, 4])


class FailsOnce(Tasks):
    """A server that fails at its first order."""

    failure = 500

    def order(self, project, body):
        if self.failure:
            status, self.failure = self.failure, None
            self.fail(project, body, TASKS.ApiError("POST /tasks", status))
        return super().order(project, body)


class NeverFirst(Tasks):
    """A server that fails at every order that takes the place of task 1."""

    def order(self, project, body):
        if ORDERS.SUCCESSOR.search(body["message"]).group(1) == "1":
            self.fail(project, body, TASKS.ApiError("POST /tasks", 500))
        return super().order(project, body)


class Server:
    """The process of a server.

    Args:
        returncode: how it ended before it answered, None while it runs.
    """

    def __init__(self, returncode):
        self.returncode = returncode
        self.ended = []

    def poll(self):
        return self.returncode

    def terminate(self):
        self.ended.append("terminated")

    def wait(self):
        self.ended.append("waited for")
        return self.returncode


class TestSettle(unittest.TestCase):
    def settle(self, server, tasks):
        with (
            mock.patch.object(START.subprocess, "Popen", return_value=server) as popen,
            mock.patch.object(START, "await_ready", return_value=True) as ready,
            mock.patch.object(START, "account", tasks.account),
            mock.patch.object(START, "datetime", mock.Mock(now=lambda _: NOW)),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            left = START.settle(ENV, "folder")
        self.asked = ready.call_args.args[0]
        return left, popen.call_args

    def test_the_started_tasks_end_and_the_queued_ones_wait(self):
        tasks = Tasks([task(1, status="running"), task(2)])
        left, _ = self.settle(Server(None), tasks)
        self.assertEqual(tasks.status(1, 2), ["stopped", "waiting"])
        self.assertEqual(list(left.queued), [2])

    def test_a_started_task_that_could_not_be_stopped_is_told(self):
        tasks = Tasks([task(1, status="running"), task(3, status="running")])
        tasks.once = {"/tasks/1/stop": TimeoutError("timed out")}
        left, _ = self.settle(Server(None), tasks)
        self.assertEqual(tasks.status(1, 3), ["running", "stopped"])
        order_again(tasks, left)
        self.assertEqual(tasks.status(1), ["stopped"])

    def test_nobody_reaches_the_server_that_settles(self):
        server = Server(None)
        _, (command, options) = self.settle(server, Tasks([]))
        self.assertEqual(command, ([PROGRAM],))
        env = options["env"]
        self.assertEqual(env["SEMAPHORE_INTERFACE"], "127.0.0.1")
        self.assertEqual(env["SEMAPHORE_CONFIG_PATH"], "folder")
        self.assertNotEqual(env["SEMAPHORE_PORT"], ENV["SEMAPHORE_PORT"])
        self.assertEqual(self.asked, int(env["SEMAPHORE_PORT"].removeprefix(":")))
        self.assertEqual(server.ended, ["terminated", "waited for"])

    def test_a_server_without_its_database_ends_the_container(self):
        for returncode, code in ((3, 3), (0, 1)):
            with (
                mock.patch.object(
                    START.subprocess, "Popen", return_value=Server(returncode)
                ),
                self.subTest(returncode=returncode),
                self.assertRaises(SystemExit) as ended,
            ):
                START.settle(ENV, "folder")
            self.assertEqual(ended.exception.code, code)


class TestStart(unittest.TestCase):
    def main(self, in_the_new_process, **steps):
        """Args:
            in_the_new_process: which side of the split goes on.
            steps: what the steps of the program do.

        Returns:
            The calls that hand over to the server, and the log.
        """
        with (
            mock.patch.object(START, "detached", return_value=in_the_new_process),
            mock.patch.object(START, "await_ready", return_value=in_the_new_process),
            mock.patch.multiple(
                START, **{name: mock.Mock(**how) for name, how in steps.items()}
            ),
            mock.patch.object(START.os, "execve") as execve,
            contextlib.redirect_stderr(io.StringIO()) as log,
        ):
            START.main(ENV)
        return execve.call_args_list, log.getvalue()

    def test_no_error_keeps_the_server_down(self):
        for error in (
            TASKS.ApiError("GET /projects", 500),
            TimeoutError("late"),
            TypeError("no list"),
            KeyError("created"),
        ):
            with self.subTest(error=error):
                calls, log = self.main(False, settle={"side_effect": error})
                self.assertEqual(calls, [mock.call(PROGRAM, [PROGRAM], ENV)])
                self.assertIn(repr(error), log)

    def test_an_error_after_the_start_reaches_the_log(self):
        _, log = self.main(
            True,
            settle={"return_value": LONG_AGO},
            search_again={"side_effect": KeyError("created")},
            time={},
        )
        self.assertIn("the queued tasks still wait: KeyError('created')", log)
        self.assertIn("what is still queued waits for the next start", log)

    def test_the_new_process_belongs_to_nobody_who_waits_for_it(self):
        for forks, goes_on in (([5], False), ([0, 0], True)):
            system = mock.Mock(fork=mock.Mock(side_effect=forks))
            with mock.patch.object(START, "os", system), self.subTest(forks=forks):
                self.assertIs(START.detached(), goes_on)
                self.assertEqual(system.fork.call_count, len(forks))
                self.assertEqual(system.waitpid.called, not goes_on)

    def test_only_the_end_of_the_server_stops_the_wait(self):
        answers = [OSError("refused"), OSError("refused"), contextlib.nullcontext()]
        for lives, ready in ((True,) * 3, True), ((True, True, False), False):
            with (
                mock.patch.object(START, "time"),
                mock.patch.object(START.urllib.request, "urlopen", side_effect=answers),
                self.subTest(lives=lives),
            ):
                alive = mock.Mock(side_effect=lives)
                self.assertIs(START.await_ready(1, alive), ready)

    def test_every_missing_setting_is_named(self):
        for name in ENV:
            env = {key: value for key, value in ENV.items() if key != name}
            with self.subTest(name=name), self.assertRaisesRegex(SystemExit, name):
                START.main(env)


class TestAccount(unittest.TestCase):
    def account(self, call, returncode=0, said="0123456789ab"):
        """Args:
            call: stands in for a request of the client.
            returncode: how the command that makes the token ends.
            said: what it prints.

        Raises:
            KeyError: always, from the middle of the work of the account.
        """
        answer = subprocess.CompletedProcess([], returncode, f"{said}\n", "detail")
        with (
            mock.patch.object(START.subprocess, "run", return_value=answer) as run,
            mock.patch.object(START.Api, "call", call),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.run_command = run
            with START.account(ENV, 1, "customer", "config.json") as api:
                self.assertEqual(
                    (api.token, api.root), (said, "http://127.0.0.1:1/api")
                )
                raise KeyError("in the middle")

    def test_the_token_is_deleted_whatever_happens(self):
        for error in (None, TASKS.ApiError("DELETE", 500), TypeError("no answer")):
            call = mock.Mock(side_effect=error)
            with self.subTest(error=error), self.assertRaises(KeyError):
                self.account(call)
            call.assert_called_once_with("DELETE", "/user/tokens/01234567")

    def test_a_token_that_cannot_be_deleted_ends_by_itself(self):
        with self.assertRaises(KeyError):
            self.account(mock.Mock())
        (command,) = self.run_command.call_args.args
        self.assertEqual(command[command.index("--ttl") + 1], "30m")

    def test_only_an_account_that_is_gone_is_a_refusal(self):
        for said, passes in (
            ("user with login customer not found", False),
            ("dial tcp: connection refused", True),
            ("gorp: multiple rows returned", True),
        ):
            with self.subTest(said=said), self.assertRaises(TASKS.ApiError) as error:
                self.account(mock.Mock(), 1, said)
            self.assertEqual(TASKS.passes(error.exception), passes)
            self.assertNotIn(said, str(error.exception))


if __name__ == "__main__":
    unittest.main()
