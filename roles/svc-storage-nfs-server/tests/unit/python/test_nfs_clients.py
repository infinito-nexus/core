from __future__ import annotations

import unittest

from ansible.errors import AnsibleFilterError
from jinja2 import Environment, StrictUndefined, select_autoescape

from ._clients import SETTING, allowed_clients, prepare_tasks, role_filters

NODES = ["10.0.0.10", "10.0.0.11"]
CHECK = "✅ Assert the controller is one of the clients the exports name"
WRITERS = {
    "ansible.builtin.file",
    "ansible.builtin.include_tasks",
    "ansible.posix.mount",
}


def _check() -> dict:
    return next(task for task in prepare_tasks() if task["name"] == CHECK)[
        "ansible.builtin.assert"
    ]


def _environment() -> Environment:
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters.update(role_filters())
    return env


def _facts(controller: str, extra: list) -> dict:
    """
    Args:
        controller: the address the controller reports.
        extra: the value of ``SVC_STORAGE_NFS_SERVER_STATE_ALLOWED_CIDRS``.
    """
    return {
        "svc_storage_nfs_server_allowed_ips": allowed_clients(NODES, extra),
        "svc_storage_nfs_server_controller_address": {"stdout": f"{controller}\n"},
    }


def _passes(controller: str, extra: list) -> bool:
    env = _environment()
    return all(
        env.compile_expression(condition)(**_facts(controller, extra))
        for condition in _check()["that"]
    )


class TestAdditionalClients(unittest.TestCase):
    def test_an_address_named_twice_is_listed_once(self):
        self.assertEqual(
            allowed_clients([*NODES, NODES[0]], [NODES[1], "10.0.0.11/32"]), NODES
        )

    def test_an_entry_that_names_every_host_is_refused(self):
        for entry in ("*", " * ", "0.0.0.0/0", "0.0.0.0/0.0.0.0", "::/0"):
            with (
                self.subTest(entry=entry),
                self.assertRaisesRegex(
                    AnsibleFilterError, f"{SETTING}.*names every host.*203\\.0\\.113"
                ),
            ):
                allowed_clients(NODES, ["203.0.113.7", entry])

    def test_an_entry_that_is_no_address_is_refused(self):
        for entry in ("", None, 42, "nfs.example.org", "10.0.0.7/24", "*.example.org"):
            with (
                self.subTest(entry=entry),
                self.assertRaisesRegex(AnsibleFilterError, SETTING),
            ):
                allowed_clients(NODES, [entry])

    def test_a_value_that_is_no_list_is_refused(self):
        for value in ("10.0.0.0/24", None, {"10.0.0.0/24": True}):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(AnsibleFilterError, SETTING),
            ):
                allowed_clients(NODES, value)

    def test_a_node_without_an_address_is_refused(self):
        with self.assertRaisesRegex(AnsibleFilterError, "storage node"):
            allowed_clients([NODES[0], ""], [])


class TestControllerCheck(unittest.TestCase):
    def test_a_controller_that_is_a_node_passes(self):
        self.assertTrue(_passes(NODES[0], []))

    def test_a_controller_the_list_covers_passes(self):
        for extra in (["203.0.113.7"], ["203.0.113.0/24"]):
            with self.subTest(extra=extra):
                self.assertTrue(_passes("203.0.113.7", extra))

    def test_a_controller_in_neither_list_is_stopped(self):
        for extra in ([], ["198.51.100.0/24"], ["2001:db8::/48"]):
            with self.subTest(extra=extra):
                self.assertFalse(_passes("203.0.113.7", extra))

    def test_the_message_names_the_setting_and_the_address_to_add(self):
        message = (
            _environment()
            .from_string(_check()["fail_msg"])
            .render(**_facts("203.0.113.7", []))
        )
        self.assertIn(SETTING, message)
        self.assertIn("203.0.113.7", message)

    def test_clients_are_checked_before_the_server_is_changed(self):
        tasks = prepare_tasks()
        checked = max(
            index
            for index, task in enumerate(tasks)
            if task["name"] == CHECK
            or "svc_storage_nfs_server_allowed_ips"
            in (task.get("ansible.builtin.set_fact") or {})
        )
        written = min(
            index for index, task in enumerate(tasks) if WRITERS.intersection(task)
        )
        self.assertLess(checked, written)


if __name__ == "__main__":
    unittest.main()
