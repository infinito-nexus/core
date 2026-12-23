# covers: roles/svc-net-tor/** roles/svc-net-tor/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/sys-svc-compose/templates/base.yml.j2 roles/sys-svc-container/defaults/main.yml roles/sys-svc-container/templates/base.yml.j2 roles/sys-svc-container/templates/deploy.yml.j2 roles/sys-svc-container/templates/resource.yml.j2
from __future__ import annotations

import unittest

from .test_rolling_update import render


class TestInitProcess(unittest.TestCase):
    def test_tor_runs_under_an_init_in_both_modes(self) -> None:
        for swarm in (True, False):
            with self.subTest(swarm=swarm):
                self.assertIn("    init: true", render(swarm).splitlines())


if __name__ == "__main__":
    unittest.main()
