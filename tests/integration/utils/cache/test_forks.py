# covers: utils/cache/forks.py utils/cache/applications.py utils/cache/users/__init__.py
"""What a forked worker built reaches the caches of its parent."""

from __future__ import annotations

import os
import tempfile
import unittest
import unittest.mock as mock
from functools import partial
from pathlib import Path

from utils.cache import applications, forks, users
from utils.tests.caches import reset_caches


def in_a_worker(work) -> int:
    """Args:
        work: called without arguments in a forked process.

    Returns:
        The exit code of that process, 0 when *work* returned.
    """
    worker = os.fork()
    if worker == 0:
        code = 1
        try:
            work()
            code = 0
        finally:
            os._exit(code)
    return os.waitstatus_to_exitcode(os.waitpid(worker, 0)[1])


class TestTheCaches(unittest.TestCase):
    def test_the_parent_reads_the_defaults_a_worker_built(self) -> None:
        self.addCleanup(reset_caches, files_changed=True)
        for build, cache in (
            (
                applications.get_application_defaults,
                applications._APPLICATIONS_DEFAULTS_CACHE,
            ),
            (users.get_user_defaults, users._USERS_DEFAULTS_CACHE),
        ):
            reports = forks.Reports()
            reports.listen()
            self.addCleanup(reports.file.close)
            roles = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
            with (
                self.subTest(build=build.__name__),
                mock.patch.object(forks, "REPORTS", reports),
            ):
                self.assertEqual(0, in_a_worker(partial(build, roles_dir=roles)))
                self.assertNotIn(str(roles), cache)
                reports.take()
                self.assertIn(str(roles), cache)
                self.assertEqual(build(roles_dir=roles), cache[str(roles)])


if __name__ == "__main__":
    unittest.main()
