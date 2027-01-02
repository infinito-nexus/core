# covers: utils/tests/parts.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.tests.parts import FILE_META_TEST_PARTS, deal, part_files

PATTERN = "test*.py"


class TestDeal(unittest.TestCase):
    def test_every_file_lands_in_exactly_one_part(self) -> None:
        files = [f"test_{number}.py" for number in range(11)]
        parts = deal(files, {"test_3.py": 9}, 1, 4)
        self.assertEqual(len(parts), 4)
        self.assertEqual(sorted(file for part in parts for file in part), sorted(files))

    def test_the_slow_file_shares_its_part_with_fewer_others(self) -> None:
        files = [f"test_{number}.py" for number in range(9)]
        slow, other = deal(files, {"test_8.py": 6}, 1, 2)
        self.assertEqual(slow, ["test_8.py", "test_6.py"])
        self.assertEqual(len(other), 7)

    def test_the_split_does_not_depend_on_the_order_of_the_files(self) -> None:
        files = [f"test_{number}.py" for number in range(7)]
        seconds = {"test_2.py": 3.0, "test_5.py": 3.0}
        self.assertEqual(deal(files, seconds, 1, 3), deal(files[::-1], seconds, 1, 3))


class TestPartFiles(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        for name in (
            "tests/integration/deep/test_a.py",
            "tests/integration/helper.py",
            "tests/unit/test_other_suite.py",
            "roles/web-app-x/tests/integration/python/test_b.py",
            "roles/web-app-x/tests/unit/python/test_other_suite.py",
        ):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).touch()
        meta = self.root / FILE_META_TEST_PARTS
        meta.parent.mkdir()
        meta.write_text("integration:\n  other: 1\n  files: {}\n")

    def part(self, part: str) -> list[str]:
        return part_files(self.root, "integration", part, PATTERN)

    def test_role_local_files_belong_to_the_suite(self) -> None:
        self.assertEqual(
            self.part("1/1"),
            [
                "roles/web-app-x/tests/integration/python/test_b.py",
                "tests/integration/deep/test_a.py",
            ],
        )

    def test_a_part_without_a_file_is_an_error(self) -> None:
        with self.assertRaisesRegex(SystemExit, "holds no test file"):
            self.part("3/3")

    def test_a_part_that_does_not_exist_is_an_error(self) -> None:
        for part in ("0/2", "3/2", "2", "1/0", "a/b", ""):
            with (
                self.subTest(part=part),
                self.assertRaisesRegex(SystemExit, "<number>/<count>"),
            ):
                self.part(part)


if __name__ == "__main__":
    unittest.main()
