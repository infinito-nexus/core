# covers: utils/cache/forks.py
from __future__ import annotations

import os
import pickle
import sys
import types
import unittest
import unittest.mock as mock
from functools import partial

from utils.cache import forks

SHARED = "a_module_with_a_cache"


def in_a_worker(work) -> None:
    """
    Args:
        work: called without arguments while the process has another id.
    """
    with mock.patch.object(os, "getpid", return_value=os.getpid() + 1):
        work()


class TestReports(unittest.TestCase):
    def setUp(self) -> None:
        self.cache: dict[str, object] = {}
        module = types.ModuleType(SHARED)
        module.CACHE = self.cache
        self.enterContext(mock.patch.dict(sys.modules, {SHARED: module}))
        self.reports = forks.Reports()

    def listen(self) -> None:
        self.reports.listen()
        self.addCleanup(self.reports.file.close)

    def built(self, key: str, value: object) -> None:
        in_a_worker(lambda: self.reports.built(SHARED, "CACHE", key, value))

    def test_the_parent_takes_what_each_worker_built(self) -> None:
        self.listen()
        self.built("/roles", {"a": {"b": [1, None]}})
        self.reports.take()
        self.assertEqual({"/roles": {"a": {"b": [1, None]}}}, self.cache)
        self.built("/other", {})
        self.built("/third", {"c": True})
        self.reports.take()
        self.assertEqual(
            {"/roles": {"a": {"b": [1, None]}}, "/other": {}, "/third": {"c": True}},
            self.cache,
        )

    def test_an_entry_is_taken_once(self) -> None:
        self.listen()
        self.built("/roles", {})
        self.reports.take()
        self.cache.clear()
        self.reports.take()
        self.assertEqual({}, self.cache)

    def test_the_parent_does_not_report_to_itself(self) -> None:
        self.listen()
        self.reports.built(SHARED, "CACHE", "/roles", {})
        self.reports.take()
        self.assertEqual({}, self.cache)

    def test_a_process_nobody_listens_to_reports_nothing(self) -> None:
        self.reports.built(SHARED, "CACHE", "/roles", {})
        self.reports.take()
        self.assertEqual({}, self.cache)

    def test_a_worker_leaves_the_entries_to_its_parent(self) -> None:
        self.listen()
        self.built("/roles", {})
        in_a_worker(self.reports.take)
        self.reports.take()
        self.assertEqual({"/roles": {}}, self.cache)

    def test_the_next_entry_arrives_after_every_part_of_one(self) -> None:
        self.listen()
        write = os.pwrite

        def part(length, error, file, entry, start):
            written = write(file, entry[:length], start)
            if error:
                raise error("No space left on device")
            return written

        lost = {str(number): number for number in range(20)}
        size = len(pickle.dumps((SHARED, "CACHE", "/lost", lost)))
        for length in range(size):
            for error in (None, OSError):
                with self.subTest(length=length, error=error):
                    with mock.patch.object(os, "pwrite", partial(part, length, error)):
                        self.built("/lost", lost)
                    self.built("/roles", {"length": length})
                    self.reports.take()
                    self.assertEqual({"/roles": {"length": length}}, self.cache)


if __name__ == "__main__":
    unittest.main()
