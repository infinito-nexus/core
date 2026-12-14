"""Lint: every role opts into Wazuh, declares its canary and ships secret probes the same way.

No role may wire Wazuh differently from the others: an opt-in is the shared
service entry gated on the Wazuh role, a canary needs a published HTTP port,
and secret probes belong to a role with a rule block. See
:func:`utils.roles.applications.services.wazuh_opt_in.opt_in_shape_errors`.
"""

from __future__ import annotations

import unittest

from utils.cache import ROLES_DIR
from utils.cache.applications import get_application_defaults
from utils.roles.applications.services.wazuh_opt_in import opt_in_shape_errors


class TestWazuhOptInShape(unittest.TestCase):
    def test_every_role_uses_the_one_wazuh_opt_in_shape(self):
        errors = opt_in_shape_errors(
            get_application_defaults(roles_dir=ROLES_DIR), ROLES_DIR
        )
        if errors:
            self.fail("Wazuh opt-in shape violations:\n" + "\n".join(errors))


if __name__ == "__main__":
    unittest.main()
