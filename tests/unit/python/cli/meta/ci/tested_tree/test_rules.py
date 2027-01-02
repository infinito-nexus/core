# covers: cli/meta/ci/tested_tree/rules.py
from __future__ import annotations

import unittest

from cli.meta.ci.tested_tree import rules

DIGEST = "sha256:" + "a" * 64


class TestRecordedImages(unittest.TestCase):
    def test_only_a_whole_line_of_the_runner_is_a_record(self) -> None:
        for line in (
            f"ci-image debian {DIGEST}",
            f"2026-12-20T09:00:00.1Z echo ci-image debian {DIGEST}",
            f"2026-12-20T09:00:00.1Z ci-image debian {DIGEST} ",
            f"2026-12-20T09:00:00.1Z ci-image debian {DIGEST[:-1]}",
            "2026-12-20T09:00:00.1Z ci-image debian ci-latest",
        ):
            with self.subTest(line=line), self.assertRaises(rules.RefusedError):
                rules.recorded_images(line, ("debian",))

    def test_the_log_may_start_with_a_byte_order_mark_and_end_lines_with_cr(
        self,
    ) -> None:
        log = f"\ufeff2026-12-20T09:00:00.1Z ci-image debian {DIGEST}\r\n"
        self.assertEqual(rules.recorded_images(log, ("debian",)), {"debian": DIGEST})


class TestWorkflowFolder(unittest.TestCase):
    def test_a_shortened_tree_is_refused(self) -> None:
        tree = {"truncated": True, "tree": [{"path": ".github", "sha": "a"}]}
        with self.assertRaises(rules.RefusedError):
            rules.workflow_folder(tree)

    def test_a_tree_without_the_folder_is_no_clear_answer(self) -> None:
        with self.assertRaises(ValueError):
            rules.workflow_folder({"truncated": False, "tree": []})


if __name__ == "__main__":
    unittest.main()
