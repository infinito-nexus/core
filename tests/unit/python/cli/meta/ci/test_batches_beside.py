# covers: cli/meta/ci/matrix.py cli/meta/ci/beside.py
from __future__ import annotations

import io
import json
import unittest
import unittest.mock as mock
from contextlib import ExitStack, redirect_stderr, redirect_stdout

from cli.meta.ci import matrix

from ._matrix_entry import entry


class TestBatchesBeside(unittest.TestCase):
    def _slots(self, **answers: int) -> ExitStack:
        known = {
            "chunk_size": 2,
            "chunk_blocks": 4,
            "deploy_rows": 8,
            "parallel_rows": 5,
            "waves": 2,
            **answers,
        }
        patched = ExitStack()
        for name, answer in known.items():
            patched.enter_context(
                mock.patch.object(matrix.slots, name, return_value=answer)
            )
        return patched

    def _entries(self, priority: int, regular: int) -> list[dict]:
        return [
            entry(f"web-app-p{index}", "0", "compose", priority=True)
            for index in range(priority)
        ] + [entry(f"web-app-r{index}", "0", "compose") for index in range(regular)]

    def _indices(
        self,
        priority: int,
        regular: int,
        *,
        queue_rows: bool = False,
        **answers: int,
    ) -> list[str]:
        with self._slots(**answers):
            batches = matrix.batches_beside(
                self._entries(priority, regular), 0, queue_rows=queue_rows
            )
        return [batch["index"] for batch in batches]

    def test_priority_and_regular_rows_share_the_places(self) -> None:
        self.assertEqual(self._indices(3, 2), ["1", "2", "3"])
        self.assertEqual(self._indices(3, 3), [])

    def test_waiting_rows_may_fill_every_wave_of_the_queue_window(self) -> None:
        self.assertEqual(self._indices(3, 3, queue_rows=True), ["1", "2", "3"])
        for parallel, named in ((3, ["1", "2", "3"]), (2, [])):
            with self.subTest(parallel=parallel):
                self.assertEqual(
                    self._indices(3, 3, queue_rows=True, parallel_rows=parallel),
                    named,
                )

    def test_only_the_rows_the_run_job_cap_leaves_are_counted(self) -> None:
        self.assertEqual(self._indices(3, 3, deploy_rows=5), ["1", "2", "3"])
        self.assertEqual(self._indices(3, 3, deploy_rows=-1), ["1", "2", "3"])

    def test_the_priority_rows_star_the_batches_they_fill(self) -> None:
        with self._slots():
            batches = matrix.batches_beside(self._entries(3, 2), 0, queue_rows=False)
        self.assertEqual([batch["marker"] for batch in batches], [" ⭐", "", ""])

    def test_the_command_prints_them_for_the_index_it_resumes_from(self) -> None:
        out = io.StringIO()
        with (
            self._slots(),
            mock.patch.object(matrix, "entries_of", return_value=self._entries(0, 5)),
            redirect_stdout(out),
        ):
            self.assertEqual(
                matrix.main(["--beside", "2", "--queue-rows", "false", "--sweep", "0"]),
                0,
            )
        self.assertEqual(
            [batch["index"] for batch in json.loads(out.getvalue())], ["2", "3"]
        )

    def test_the_command_lets_rows_wait_only_when_it_is_told(self) -> None:
        for told, count in (("false", 0), ("true", 3)):
            out = io.StringIO()
            with (
                self.subTest(told=told),
                self._slots(),
                mock.patch.object(
                    matrix, "entries_of", return_value=self._entries(0, 6)
                ),
                redirect_stdout(out),
            ):
                matrix.main(["--beside", "0", "--queue-rows", told, "--sweep", "0"])
                self.assertEqual(len(json.loads(out.getvalue())), count)

    def test_the_command_refuses_a_plan_that_leaves_the_queue_open(self) -> None:
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            matrix.main(["--beside", "0", "--sweep", "0"])


if __name__ == "__main__":
    unittest.main()
