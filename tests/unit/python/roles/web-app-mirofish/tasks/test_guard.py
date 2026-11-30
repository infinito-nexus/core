from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

APP = "web-app-mirofish"
ROLE = PROJECT_ROOT / "roles" / APP
GUARD = load_yaml_str(read_text(str(ROLE / "tasks" / "utils" / "stack" / "guard.yml")))
BRIDGE = ROLE / "tasks" / "utils" / "stack.yml"
CANONICAL_BRIDGE = PROJECT_ROOT / "roles" / "svc-stack" / "files" / "bridge.yml"
ZEP_TASK = GUARD[0]


def _env() -> Environment:
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
    )
    env.filters["bool"] = bool
    return env


def holds(key: object) -> bool:
    """Return whether the Zep opt-in assertion passes for one key value.

    Args:
        key: the value ``credentials.zep_api_key`` resolves to.
    """
    env = _env()
    return all(
        env.compile_expression(expression)(MIROFISH_ZEP_API_KEY=key)
        for expression in ZEP_TASK["ansible.builtin.assert"]["that"]
    )


class TestZepOptInGate(unittest.TestCase):
    def test_an_empty_key_stops_the_role(self) -> None:
        self.assertFalse(holds(""))

    def test_a_blank_key_stops_the_role(self) -> None:
        self.assertFalse(holds("   "))

    def test_an_operator_key_lets_the_role_start(self) -> None:
        self.assertTrue(holds("z_operator-zep-key"))

    def test_the_message_names_the_key(self) -> None:
        self.assertIn(
            "credentials.zep_api_key", ZEP_TASK["ansible.builtin.assert"]["fail_msg"]
        )

    def test_the_message_names_the_data_egress(self) -> None:
        message = ZEP_TASK["ansible.builtin.assert"]["fail_msg"]
        self.assertIn("leaves this deployment for Zep Cloud", message)
        self.assertIn("uploaded document", message)

    def test_the_gate_is_the_first_check(self) -> None:
        self.assertIn("Zep Cloud opt-in", ZEP_TASK["name"])


class TestGateRunsBeforeAnythingStarts(unittest.TestCase):
    def test_the_guard_only_asserts(self) -> None:
        for task in GUARD:
            with self.subTest(task=task["name"]):
                self.assertEqual(
                    [key for key in task if key not in ("name", "quiet")],
                    ["ansible.builtin.assert"],
                )

    def test_the_role_enters_the_stack_through_the_canonical_bridge(self) -> None:
        self.assertEqual(read_text(str(BRIDGE)), read_text(str(CANONICAL_BRIDGE)))


if __name__ == "__main__":
    unittest.main()
