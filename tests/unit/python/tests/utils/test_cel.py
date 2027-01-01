# covers: tests/utils/cel.py
from __future__ import annotations

import unittest

from tests.utils.cel import CelError, evaluate, refusals

SCOPE = {"object": {"spec": {"count": 1, "names": ["a", "b"]}}}


class TestEvaluate(unittest.TestCase):
    def test_a_field_is_asked_for_below_what_is_there(self) -> None:
        self.assertTrue(evaluate("has(object.spec.count)", SCOPE))
        self.assertFalse(evaluate("has(object.spec.other)", SCOPE))

    def test_a_question_below_a_missing_field_is_an_error(self) -> None:
        for expression in ("has(object.status.phase)", "!has(object.status.phase)"):
            with self.subTest(expression), self.assertRaises(CelError):
                evaluate(expression, SCOPE)

    def test_an_optional_field_has_another_value_when_it_is_missing(self) -> None:
        self.assertEqual(7, evaluate("object.?status.?phase.orValue(7)", SCOPE))
        self.assertEqual(1, evaluate("object.spec.?count.orValue(7)", SCOPE))

    def test_a_number_is_no_truth(self) -> None:
        self.assertFalse(evaluate("object.spec.count == true", SCOPE))
        with self.assertRaises(CelError):
            evaluate("!object.spec.count", SCOPE)

    def test_what_it_does_not_know_it_refuses(self) -> None:
        for expression in ("object.spec.names.map(n, n)", "1 ? 2 : 3", "has(1)"):
            with self.subTest(expression), self.assertRaises(CelError):
                evaluate(expression, SCOPE)


class TestRefusals(unittest.TestCase):
    def test_a_rule_that_cannot_be_evaluated_refuses(self) -> None:
        rules = {
            "holds": "object.spec.names.all(name, name in ['a', 'b'])",
            "fails": "object.spec.count == 2",
            "breaks": "!has(object.status.phase)",
        }
        policy = {
            "spec": {
                "validations": [
                    {"expression": expression, "message": message}
                    for message, expression in rules.items()
                ]
            }
        }
        self.assertEqual(["fails", "breaks"], refusals(policy, SCOPE))


if __name__ == "__main__":
    unittest.main()
