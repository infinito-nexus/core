# covers: tests/utils/ci/matrix.py
from __future__ import annotations

import unittest

from tests.utils.ci.matrix import INIT_VARS_HOOK, include_rows, init_vars, render


class TestIncludeRows(unittest.TestCase):
    def test_returns_the_include_rows_in_order(self) -> None:
        rows = [{"part": "b"}, {"part": "a"}]
        self.assertEqual(
            include_rows({"strategy": {"matrix": {"include": rows}}}), rows
        )

    def test_a_job_without_include_rows_has_one_empty_row(self) -> None:
        for job in ({}, {"strategy": {"matrix": {"mode": ["compose"]}}}):
            with self.subTest(job=job):
                self.assertEqual(include_rows(job), [{}])


class TestRender(unittest.TestCase):
    def test_fills_in_every_reference_of_the_row(self) -> None:
        self.assertEqual(
            render("${{ matrix.part }}/${{matrix.mode}}", {"part": "a", "mode": "b"}),
            "a/b",
        )

    def test_leaves_other_expressions_alone(self) -> None:
        text = "${{ env.ACT }} {{ lookup('deployment').running }}"
        self.assertEqual(render(text, {"ACT": "x"}), text)

    def test_a_key_the_row_lacks_raises(self) -> None:
        with self.assertRaises(KeyError):
            render("${{ matrix.part }}", {})


class TestInitVars(unittest.TestCase):
    def test_fills_in_the_row_and_parses_the_fragment(self) -> None:
        job = {"env": {INIT_VARS_HOOK: '"a": ["x"], "b": ${{ matrix.skip }}'}}
        self.assertEqual(init_vars(job, {"skip": '["y"]'}), {"a": ["x"], "b": ["y"]})

    def test_a_job_without_the_hook_sets_no_vars(self) -> None:
        for job in ({}, {"env": {}}, {"env": {INIT_VARS_HOOK: ""}}):
            with self.subTest(job=job):
                self.assertEqual(init_vars(job, {}), {})


if __name__ == "__main__":
    unittest.main()
