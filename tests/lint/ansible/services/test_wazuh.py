from __future__ import annotations

import unittest

from utils.cache import ROLES_DIR
from utils.cache.applications import get_application_defaults
from utils.roles.applications.services.wazuh import rule_block_errors, tag_errors
from utils.roles.applications.services.wazuh.log_files import log_file_errors
from utils.roles.applications.services.wazuh.opt_in import (
    opt_in_shape_errors,
    opt_out_errors,
)
from utils.roles.applications.services.wazuh.owasp import owasp_errors


class TestWazuh(unittest.TestCase):
    def test_every_wazuh_check_passes(self):
        defaults = get_application_defaults(roles_dir=ROLES_DIR)
        checks = (
            ("Wazuh log file declarations", lambda: log_file_errors(ROLES_DIR)),
            (
                "Wazuh opt-in shape violations",
                lambda: opt_in_shape_errors(defaults, ROLES_DIR),
            ),
            ("Wazuh opt-outs without a reason", lambda: opt_out_errors(defaults)),
            ("OWASP mapping violations", lambda: owasp_errors(ROLES_DIR)),
            (
                "Wazuh rule block violations",
                lambda: rule_block_errors(defaults, ROLES_DIR),
            ),
            ("Wazuh tag violations", lambda: tag_errors(defaults, ROLES_DIR)),
        )
        for message, errors in checks:
            with self.subTest(check=message):
                found = errors()
                if found:
                    self.fail(f"{message}:\n" + "\n".join(found))


if __name__ == "__main__":
    unittest.main()
