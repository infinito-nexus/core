# covers: cli/administration/deploy/ci/trigger/ledger.py
from __future__ import annotations

import pathlib
import tempfile
import unittest

from cli.administration.deploy.ci.trigger import ledger

_FORK = "https://github.com/fork/r/actions/runs/1"  # nocheck: url
_UPSTREAM = "https://github.com/up/r/actions/runs/2"  # nocheck: url
_FIRST = "https://github.com/o/r/actions/runs/7"  # nocheck: url
_SECOND = "https://github.com/o/r/actions/runs/8"  # nocheck: url
_OTHER_BRANCH = "https://github.com/o/r/actions/runs/9"  # nocheck: url


class TestLedger(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = str(pathlib.Path(scratch.name) / "nested" / "ledger.json")

    def _record(self, output: str, sources: list[str], branch: str) -> dict:
        """Args:
        output: what the dispatch printed.
        sources: the runs the line was built from.
        branch: the branch dispatched.

        Returns:
            the entry recorded.
        """
        return ledger.record(
            self.path,
            repo="o/r",
            branch=branch,
            output=output,
            sources=sources,
            tokens=len(sources),
        )

    def test_a_missing_ledger_is_an_empty_chain(self) -> None:
        self.assertEqual(ledger.chain(self.path, "o/r", "b"), [])

    def test_the_chain_reads_back_most_recent_first_and_deduplicated(self) -> None:
        self._record(f"Created workflow_dispatch\n{_FIRST}\n", [_FORK, _UPSTREAM], "b")
        self._record(f"{_SECOND}\n", [_FIRST, _FORK], "b")
        self._record(f"{_OTHER_BRANCH}\n", [_FORK], "other")
        self.assertEqual(
            ledger.chain(self.path, "o/r", "b"), [_SECOND, _FIRST, _FORK, _UPSTREAM]
        )
        self.assertEqual(ledger.chain(self.path, "fork/r", "b"), [])

    def test_a_dispatch_without_a_run_url_keeps_its_time_and_sources(self) -> None:
        entry = self._record("", [_FORK], "b")
        self.assertEqual(entry["run"], "")
        self.assertTrue(entry["dispatched"])
        self.assertEqual(entry["tokens"], 1)
        self.assertEqual(ledger.chain(self.path, "o/r", "b"), [_FORK])
