from __future__ import annotations

import contextlib
import io
import runpy
import unittest
from unittest.mock import patch

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/sys-svc-compose/files/python/writer_count.py"
URLS = ["http://m1:8010/writer", "http://m2:8010/writer", "http://m3:8010/writer"]


class TestWriterCount(unittest.TestCase):
    def _run(self, writers: list[str], *further: str) -> tuple[object, str]:
        """
        Args:
            writers: the URLs that answer.
            further: arguments beside the URLs of the electors.

        Returns:
            The exit code and what was printed.
        """

        def answer(url: str, timeout: int) -> None:
            if url not in writers:
                raise OSError(timeout)

        out = io.StringIO()
        with (
            patch("sys.argv", ["writer_count.py", *URLS, *further]),
            patch("urllib.request.urlopen", side_effect=answer),
            contextlib.redirect_stdout(out),
            self.assertRaises(SystemExit) as stop,
        ):
            runpy.run_path(str(SCRIPT))
        return stop.exception.code, out.getvalue().split()[0]

    def test_only_a_single_writer_passes(self) -> None:
        for writers, expected in (
            ([], (1, "writers=0")),
            (URLS[1:2], (0, "writers=1")),
            (URLS[:2], (1, "writers=2")),
        ):
            with self.subTest(writers=writers):
                self.assertEqual(self._run(writers), expected)

    def test_a_url_of_another_scheme_is_never_asked(self) -> None:
        other = "file:///etc/hostname"
        self.assertEqual(self._run([other, URLS[0]], other), (0, "writers=1"))


if __name__ == "__main__":
    unittest.main()
