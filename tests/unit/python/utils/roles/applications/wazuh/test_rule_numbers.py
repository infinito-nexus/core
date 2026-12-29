# covers: meta/categories.yml utils/roles/applications/wazuh/rule_numbers.py
from __future__ import annotations

import unittest

from utils.roles.applications.wazuh.rule_numbers import rule_number_errors
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import MadeUpRoles

LIMITS = "wazuh:\n  max_events: 100000\n"


class TestRuleNumbers(MadeUpRoles, unittest.TestCase):
    def numbers(self, text: str) -> list[str]:
        self.write(f"roles/web-app-demo/{ROLE_FILE_META_SERVICES}", text)
        return [error.rsplit(" ", 1)[1] for error in rule_number_errors(self.roles_dir)]

    def test_a_rule_number_is_named_with_its_place(self) -> None:
        path = "sys-svc-demo/meta/addons/watch.yml"
        self.write(f"roles/{path}", "wazuh:\n  block: 101000\n")
        self.assertEqual(
            [f"{path}: 'wazuh.block' holds the rule number 101000"],
            rule_number_errors(self.roles_dir),
        )

    def test_each_way_to_write_a_rule_number_is_refused(self) -> None:
        cases = {
            "demo:\n  monitoring:\n    rule_id: 5710\n": ["5710"],
            "demo:\n  sid: '100100'\n": ["100100"],
            "demo:\n  wazuh_rule: 5710\n": ["5710"],
            "demo:\n  alert_rule_id: 100100\n": ["100100"],
            "demo:\n  wazuh:\n    rules: [5710, 100100]\n": ["5710", "100100"],
            "demo:\n  wazuh:\n    rule:\n      id: 5710\n": ["5710"],
            "demo:\n  wazuh:\n    rules: [{id: 5710}]\n": ["5710"],
            "demo:\n  wazuh:\n    rules:\n      5710: sign-in\n": ["5710"],
            "demo:\n  wazuh:\n    100100: sign-in\n": ["100100"],
            "demo:\n  wazuh: [100000, 120000]\n": ["100000", "120000"],
            "demo:\n  note: seen by Wazuh rule 5710.\n": ["5710"],
            "demo:\n  note: seen by Rule 100100.\n": ["100100"],
            "demo:\n  monitoring:\n    reasons:\n      tier: 100200 is late\n": [
                "100200"
            ],
            "demo:\n  alert_rules:\n    first: 119999\n": ["119999"],
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(expected, self.numbers(text))

    def test_other_numbers_pass(self) -> None:
        cases = (
            "demo:\n  timeouts:\n    db_tcp_user_ms: 120000\n",
            "demo:\n  monitoring:\n    tier: 2\n",
            "demo:\n  monitoring:\n    reasons:\n      until: 2030-06-15\n",
            "demo:\n  wazuh:\n    uid: 200000\n    limits: [99999, 120001]\n",
            "demo:\n  monitoring: held off by rule 2030-01-01\n",
            "demo:\n  wazuh:\n    digest: sha256:ab100100cd\n",
            "demo:\n  alert_rules:\n    mode: 640\n",
            "demo:\n  side: 5710\n  acid: 100100\n",
            "demo:\n  rules: [8080, 8443]\n  sid: 1000\n",
            "demo:\n  note: the lifecycle rule 365 keeps a year\n",
            "- plain\n- 100100\n",
            "",
        )
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual([], self.numbers(text))

    def test_the_name_of_the_role_makes_no_number_a_rule(self) -> None:
        self.write(f"roles/web-app-wazuh/{ROLE_FILE_META_SERVICES}", LIMITS)
        self.assertEqual([], rule_number_errors(self.roles_dir))
        self.write(f"roles/web-app-demo/{ROLE_FILE_META_SERVICES}", LIMITS)
        self.assertEqual(1, len(rule_number_errors(self.roles_dir)))


if __name__ == "__main__":
    unittest.main()
