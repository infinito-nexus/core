from __future__ import annotations

import runpy
import unittest
from unittest.mock import patch

from utils.cache.files import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT / "roles/svc-ai-libretranslate-engine/files/python/health_ready.py"
)
URL = "http://127.0.0.1:5000/health"


class TestHealthReady(unittest.TestCase):
    def _run(self, answer: OSError | None) -> tuple[object, float]:
        """
        Args:
            answer: what opening the health URL raises, None when it answers.

        Returns:
            The exit code, None for a normal end, and the timeout it asked with.
        """
        with (
            patch("sys.argv", ["health_ready.py", URL, "2.5", "75"]),
            patch("urllib.request.OpenerDirector.open", side_effect=answer) as opened,
        ):
            try:
                runpy.run_path(str(SCRIPT))
                code = None
            except SystemExit as stop:
                code = stop.code
        self.assertEqual(opened.call_args.args, (URL,))
        return code, opened.call_args.kwargs["timeout"]

    def test_an_answering_engine_is_ready(self) -> None:
        self.assertEqual(self._run(None), (None, 2.5))

    def test_a_silent_engine_ends_with_the_given_code(self) -> None:
        self.assertEqual(self._run(ConnectionRefusedError()), (75, 2.5))


if __name__ == "__main__":
    unittest.main()
