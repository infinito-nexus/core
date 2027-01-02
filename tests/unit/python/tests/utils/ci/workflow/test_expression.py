# covers: tests/utils/ci/workflow/expression.py
from __future__ import annotations

import unittest

from tests.utils.ci.workflow.expression import evaluate, render, truthy

CONTEXT = {
    "inputs": {"gate": False, "resume": "2", "mode": "Auto", "empty": ""},
    "needs": {
        "lint": {"result": "success", "outputs": {}},
        "batch-0": {"result": "failure", "outputs": {"list": "[]"}},
    },
}


class TestEvaluate(unittest.TestCase):
    def _assert_values(self, cases: dict[str, object]) -> None:
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(evaluate(text, CONTEXT), expected)

    def test_and_binds_tighter_than_or_and_not_tightest(self) -> None:
        self._assert_values(
            {
                "true || false && false": True,
                "(true || false) && false": False,
                "!true || true": True,
                "!(true || true)": False,
                "${{ !inputs.gate && 1 < 2 == true }}": True,
            }
        )

    def test_and_and_or_return_the_deciding_operand(self) -> None:
        self._assert_values(
            {
                "true && 'x' || 'y'": "x",
                "false && 'x' || 'y'": "y",
                "inputs.empty || 'fallback'": "fallback",
                "'' && 'x'": "",
            }
        )

    def test_format_fills_its_places_like_github_writes_values(self) -> None:
        self._assert_values(
            {
                "format('{0}-{1}', inputs.mode, inputs.resume)": "Auto-2",
                "format('{0}|{1}', inputs.gate, inputs.missing)": "false|",
            }
        )

    def test_unequal_types_compare_as_numbers_and_text_ignores_case(self) -> None:
        self._assert_values(
            {
                "inputs.resume <= 2": True,
                "inputs.resume <= 1": False,
                "inputs.empty > 0": False,
                "inputs.missing == 0": True,
                "'two' == 2": False,
                "'two' != 2": True,
                "'two' < 3": False,
                "inputs.mode == 'auto'": True,
            }
        )

    def test_a_context_is_read_by_key_and_spread_by_star(self) -> None:
        self._assert_values(
            {
                "needs.batch-0.outputs.list": "[]",
                "needs.lint.outputs.list == ''": True,
                "contains(needs.*.result, 'failure')": True,
                "contains(needs.*.result, 'cancelled')": False,
                """contains(fromJSON('["success","skipped"]'), needs.lint.result)""": True,
                "contains('a marathon', 'Marathon')": True,
                "startsWith('Release version 1', 'release ')": True,
                "startsWith('A release', 'release')": False,
                "startsWith(inputs.missing, 'release')": False,
                "'it''s'": "it's",
            }
        )

    def test_a_status_function_is_the_callers(self) -> None:
        self.assertIs(evaluate("!cancelled()", {}, {"cancelled": lambda: True}), False)

    def test_what_github_refuses_raises(self) -> None:
        for text in ("fromJSON('')", "1 +", "(true", "true false", "true &&", "== 1"):
            with self.subTest(text), self.assertRaises(ValueError):
                evaluate(text, CONTEXT)
        with self.assertRaises(KeyError):
            evaluate("secret.name", CONTEXT)


class TestTruthy(unittest.TestCase):
    def test_only_the_empty_values_stop_a_job(self) -> None:
        for value in (None, False, "", 0, 0.0, float("nan")):
            with self.subTest(value=value):
                self.assertFalse(truthy(value))
        for value in (True, "false", "0", 1, []):
            with self.subTest(value=value):
                self.assertTrue(truthy(value))


class TestRender(unittest.TestCase):
    def test_every_part_is_filled_in_like_github_writes_it(self) -> None:
        self.assertEqual(
            render(
                "${{ inputs.mode }}/${{ inputs.gate }}/${{ inputs.none }}!", CONTEXT
            ),
            "Auto/false/!",
        )


if __name__ == "__main__":
    unittest.main()
