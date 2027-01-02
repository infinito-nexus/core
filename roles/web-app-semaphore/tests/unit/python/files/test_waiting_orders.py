from __future__ import annotations

import unittest

from ._unfinished_fake import ORDERS, task


class TestSuccessor(unittest.TestCase):
    def test_the_message_stays_within_the_column_and_names_the_task(self):
        message = ORDERS.successor(task(123, message="x" * 250))["message"]
        self.assertEqual(len(message), 250)
        self.assertTrue(message.endswith("(again after a restart: task 123)"))

    def test_a_later_restart_names_the_last_task_and_the_first(self):
        message = ORDERS.successor(task(1, message="deploy"))["message"]
        for number in (2, 3):
            message = ORDERS.successor(task(number, message=message))["message"]
            with self.subTest(number=number):
                self.assertEqual(
                    message,
                    "deploy (first ordered as task 1)"
                    f" (again after a restart: task {number})",
                )

    def test_the_order_keeps_what_was_ordered(self):
        ordered = {
            "environment": '{"A":"1"}',
            "params": {"limit": ["a"]},
            "template_id": 6,
            "playbook": "other.yml",
            "arguments": '["--check"]',
            "git_branch": "next",
            "build_task_id": 7,
            "inventory_id": 8,
            "schedule_id": 9,
            "integration_id": 10,
        }
        order = ORDERS.successor(task(1, status="waiting", **ordered))
        self.assertEqual({key: order[key] for key in ordered}, ordered)
        self.assertNotIn("status", order)


if __name__ == "__main__":
    unittest.main()
