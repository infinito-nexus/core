# covers: utils/failover/__main__.py utils/modes.py
from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from utils.failover import __main__ as cli
from utils.failover.targets import ENGINES
from utils.modes import KUBERNETES, SWARM

ENGINE = min(ENGINES)


class TestRun(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.junit = str(Path(scratch.name) / "junit.xml")

    def _arguments(self, *mode: str) -> list[str]:
        return ["run", *mode, "--engine", ENGINE, "--junit", self.junit]

    def _refused(self, *mode: str) -> str:
        said = io.StringIO()
        with contextlib.redirect_stderr(said), self.assertRaises(SystemExit):
            cli.main(self._arguments(*mode))
        return said.getvalue()

    def test_the_mode_has_to_be_named(self) -> None:
        self.assertIn("--mode", self._refused())

    def test_a_mode_without_a_lab_is_refused(self) -> None:
        self.assertIn(KUBERNETES, self._refused("--mode", KUBERNETES))

    def test_the_mode_chooses_the_lab(self) -> None:
        lab = mock.Mock(side_effect=RuntimeError("the lab of swarm"))
        with (
            mock.patch.dict(cli.LABS, {SWARM: lab}),
            self.assertRaisesRegex(RuntimeError, "the lab of swarm"),
        ):
            cli.main(self._arguments("--mode", SWARM))
        lab.assert_called_once_with(ENGINE)


if __name__ == "__main__":
    unittest.main()
