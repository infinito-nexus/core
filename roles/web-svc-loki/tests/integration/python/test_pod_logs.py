# covers: roles/web-svc-loki/templates/test.env.j2 roles/web-svc-loki/vars/main.yml group_vars/** plugins/** utils/** tests/integration/infrastructure/kubernetes/_render.py tests/integration/infrastructure/kubernetes/runtime.yml
from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes._render import _templar, _text
from utils import PROJECT_ROOT
from utils.modes import KUBERNETES

ROLE = "web-svc-loki"
CUSTOMER = "svc-k8s-api"


def _settings(customer: bool) -> list[str]:
    """
    Args:
        customer: whether the cluster belongs to a customer.

    Returns:
        The settings that the check of the role gets.
    """
    templar = _templar(ROLE, 0, KUBERNETES)
    known = templar.available_variables
    groups = {
        name: hosts for name, hosts in known["groups"].items() if name != CUSTOMER
    }
    if customer:
        groups[CUSTOMER] = known["groups"][ROLE]
    templar.available_variables = {**known, "groups": groups}
    file = PROJECT_ROOT / "roles" / ROLE / "templates/test.env.j2"
    return _text(templar, file).splitlines()


class TestPodLogs(unittest.TestCase):
    def test_the_check_waits_for_pod_logs_only_where_a_collector_reads_them(
        self,
    ) -> None:
        for customer, waits in ((False, "true"), (True, "false")):
            with self.subTest(customer=customer):
                self.assertIn(f"LOKI_TEST_POD_LOGS={waits}", _settings(customer))


if __name__ == "__main__":
    unittest.main()
