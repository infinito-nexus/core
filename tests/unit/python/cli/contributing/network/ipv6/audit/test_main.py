# covers: cli/contributing/network/ipv6/audit/__main__.py utils/networks/audit.py
import unittest

from cli.contributing.network.ipv6.audit.__main__ import render
from utils.networks.audit import NO_SURFACE, RoleAudit


class TestRender(unittest.TestCase):
    def test_every_role_prints_its_state_errors_findings_and_totals(self):
        rows = [
            RoleAudit("drv-lid-switch", NO_SURFACE, (), ()),
            RoleAudit(
                "web-app-demo",
                "verified",
                ("roles/web-app-demo/templates/app.conf.j2:1: 0.0.0.0 bind",),
                ("ipv6.note is not a known key",),
            ),
        ]
        self.assertEqual(
            render(rows).splitlines(),
            [
                "drv-lid-switch  no network surface",
                "web-app-demo    verified",
                "    schema: ipv6.note is not a known key",
                "    finding: roles/web-app-demo/templates/app.conf.j2:1: 0.0.0.0 bind",
                "",
                "totals: no network surface=1, verified=1",
            ],
        )


if __name__ == "__main__":
    unittest.main()
