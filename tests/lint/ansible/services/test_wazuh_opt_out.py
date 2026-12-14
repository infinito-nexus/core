"""Lint: a role that keeps its container logs out of Wazuh says why.

Every role that renders a compose file is collected by the host's Wazuh agent.
A literal ``services.wazuh.enabled: false`` leaves collection, so it needs a
non-empty ``services.wazuh.reason``. See
:func:`utils.roles.applications.services.wazuh.opt_in.opt_out_errors`.
"""

from __future__ import annotations

import unittest

from utils.cache import ROLES_DIR
from utils.cache.applications import get_application_defaults
from utils.roles.applications.services.wazuh.opt_in import opt_out_errors


class TestWazuhOptOut(unittest.TestCase):
    def test_every_opt_out_names_its_reason(self):
        errors = opt_out_errors(get_application_defaults(roles_dir=ROLES_DIR))
        if errors:
            self.fail("Wazuh opt-outs without a reason:\n" + "\n".join(errors))


if __name__ == "__main__":
    unittest.main()
