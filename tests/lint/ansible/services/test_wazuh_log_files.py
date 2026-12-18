"""Lint: every log file an app declares for Wazuh lies inside one of its volumes.

See :func:`utils.roles.applications.services.wazuh.log_files.log_file_errors`.
"""

from __future__ import annotations

import unittest

from utils.cache import ROLES_DIR
from utils.roles.applications.services.wazuh.log_files import log_file_errors


class TestWazuhLogFiles(unittest.TestCase):
    def test_every_declared_log_file_is_inside_a_volume(self):
        errors = log_file_errors(ROLES_DIR)
        if errors:
            self.fail("Wazuh log file declarations:\n" + "\n".join(errors))


if __name__ == "__main__":
    unittest.main()
