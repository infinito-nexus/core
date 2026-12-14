"""The dashboard stays down while a recovery runs, so it never shows a clean host.

The compose template is checked as text: a full render needs the whole
inventory, and what matters here is that the recovery switch gates the
dashboard service in both modes and defaults to off.
"""

from __future__ import annotations

import re
import unittest

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE

ROLE = PROJECT_ROOT / "roles" / "web-app-wazuh"


def _dashboard_block() -> str:
    template = read_text(str(ROLE / ROLE_FILE_TEMPL_COMPOSE))
    start = template.index("{% set service_name = 'dashboard' %}")
    return template[start:]


class TestDashboardRecovery(unittest.TestCase):
    def test_recovery_is_off_by_default(self):
        services = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))
        self.assertIs(services["console"]["recovery"], False)

    def test_swarm_runs_no_dashboard_replica_during_recovery(self):
        self.assertRegex(
            _dashboard_block(),
            r"\{% if WAZUH_DASHBOARD_RECOVERY \| bool %\}(?:\{#[^#]*#\})?\s*\{% set service_replicas_forced = 0 %\}",
        )

    def test_compose_moves_the_dashboard_to_a_profile_it_never_starts(self):
        block = _dashboard_block()
        self.assertRegex(
            block,
            r"\{% if \(WAZUH_DASHBOARD_RECOVERY \| bool\) and IS_COMPOSE_MODE %\}(?:\{#[^#]*#\})?\s*profiles:",
        )

    def test_the_dashboard_is_the_last_service_so_the_forced_replicas_end_with_it(self):
        self.assertIsNone(re.search(r"set service_name = ", _dashboard_block()[10:]))


if __name__ == "__main__":
    unittest.main()
