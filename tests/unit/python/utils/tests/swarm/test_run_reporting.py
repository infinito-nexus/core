# covers: ansible.cfg default.env meta/distros.yml
import contextlib
import io
import unittest
import unittest.mock as mock

from utils.tests.swarm import matrix, run


class TestRunReporting(unittest.TestCase):
    """Every matrix phase must state what it cost.

    A phase that only announces its start leaves the reader subtracting
    timestamps by hand, and a phase that produces no output of its own becomes
    invisible: the credential rotation spent 17 minutes of a budget-killed job
    with nothing but the 30-second sampler in between.
    """

    _RUNNERS = ((matrix, "_run"), (run, "run_step"))

    def _run_capturing(self, module, name: str, rc: int) -> tuple[int, str]:
        buffer = io.StringIO()
        with (
            mock.patch.object(module, "run_watched", return_value=rc) as watched,
            contextlib.redirect_stdout(buffer),
        ):
            returned = getattr(module, name)(
                ["true"], env={"A": "b"}, label="demo phase"
            )
        watched.assert_called_once_with(["true"], env={"A": "b"})
        return returned, buffer.getvalue()

    def test_the_exit_code_passes_through(self) -> None:
        for module, name in self._RUNNERS:
            with self.subTest(runner=f"{module.__name__}.{name}"):
                returned, _ = self._run_capturing(module, name, 7)
                self.assertEqual(returned, 7)

    def test_the_phase_announces_its_start(self) -> None:
        for module, name in self._RUNNERS:
            with self.subTest(runner=f"{module.__name__}.{name}"):
                _, output = self._run_capturing(module, name, 0)
                self.assertIn("=== swarm-matrix: demo phase ===", output)

    def test_the_phase_reports_its_duration_and_outcome(self) -> None:
        for module, name in self._RUNNERS:
            with self.subTest(runner=f"{module.__name__}.{name}"):
                _, output = self._run_capturing(module, name, 124)
                self.assertRegex(output, r"demo phase took \d+s \(rc=124\)")


if __name__ == "__main__":
    unittest.main()
