"""Lint: every OWASP Top 10:2025 category maps to rules that carry its group and have a sample.

See :func:`utils.roles.applications.services.wazuh.owasp.owasp_errors`.
"""

from __future__ import annotations

import unittest

from utils.cache import ROLES_DIR
from utils.roles.applications.services.wazuh.owasp import owasp_errors


class TestWazuhOwasp(unittest.TestCase):
    def test_every_owasp_category_is_mapped_and_proven(self):
        errors = owasp_errors(ROLES_DIR)
        if errors:
            self.fail("OWASP mapping violations:\n" + "\n".join(errors))


if __name__ == "__main__":
    unittest.main()
