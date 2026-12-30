from __future__ import annotations

import runpy
import unittest
import urllib.error
from unittest.mock import patch

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/sys-svc-compose/files/python/primary_probe_http.py"


class TestPrimaryProbeHttp(unittest.TestCase):
    def _run(self, failure: Exception | None) -> object:
        """
        Args:
            failure: what asking the check raises, None when it answers 2xx.

        Returns:
            The exit code, 0 for a normal end.
        """
        with (
            patch("sys.argv", ["primary_probe_http.py", "8008", "/primary"]),
            patch("urllib.request.urlopen", side_effect=failure) as opened,
        ):
            try:
                runpy.run_path(str(SCRIPT))
                code = 0
            except SystemExit as stop:
                code = stop.code
        self.assertEqual(opened.call_args.args, ("http://127.0.0.1:8008/primary",))
        return code

    def test_the_primary_is_told_from_a_replica_and_from_silence(self) -> None:
        refused = urllib.error.HTTPError("url", 503, "replica", None, None)
        self.addCleanup(refused.close)
        self.assertEqual(
            [self._run(failure) for failure in (None, refused, OSError())], [0, 1, 2]
        )


if __name__ == "__main__":
    unittest.main()
