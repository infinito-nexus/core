from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

VARS = PROJECT_ROOT / "roles" / "web-app-semaphore" / ROLE_FILE_VARS_MAIN
SECRET_SOURCE = re.compile(r"secrets\.|_SECRETS\b|password")


def secret_findings(variables):
    """Args:
    variables: ``SEMAPHORE_EXPORT_VARIABLES`` as ``vars/main.yml`` declares it.

    Returns:
        Every variable whose value reads a secret.
    """
    return [
        f"{name} reads a secret"
        for name, raw in sorted(variables.items())
        if SECRET_SOURCE.search(str(raw))
    ]


class TestExportEnvironmentReadsNoSecret(unittest.TestCase):
    def test_the_export_environment_reads_no_secret(self):
        declared = load_yaml_str(read_text(str(VARS)))
        self.assertTrue(declared["SEMAPHORE_EXPORT_VARIABLES"])
        self.assertEqual(secret_findings(declared["SEMAPHORE_EXPORT_VARIABLES"]), [])

    def test_negative_control_a_planted_secret_is_reported(self):
        declared = load_yaml_str(read_text(str(VARS)))
        planted = {
            **declared["SEMAPHORE_EXPORT_VARIABLES"],
            "KC_CLIENT_SECRET": "{{ SEMAPHORE_WORKSPACES_SECRETS.KC_CLIENT_SECRET }}",
        }
        self.assertEqual(secret_findings(planted), ["KC_CLIENT_SECRET reads a secret"])


if __name__ == "__main__":
    unittest.main()
