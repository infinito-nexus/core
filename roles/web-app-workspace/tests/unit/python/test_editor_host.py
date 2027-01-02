"""The browser editor listens on every family of its role network."""

from __future__ import annotations

import ipaddress
import re
import unittest

from tests.utils.templating import render_binds

HOST = re.compile(r'^ +- "--host"\n +- "(.*)"$', re.MULTILINE)


class TestTheEditorFollowsTheRoleNetwork(unittest.TestCase):
    def test_the_host_argument_covers_the_families_of_the_network(self) -> None:
        for dual, host in ((False, str(ipaddress.IPv4Address(0))), (True, "::")):
            with self.subTest(dual=dual):
                rendered = render_binds("web-app-workspace", "compose.yml.j2", dual)
                self.assertEqual([host], HOST.findall(rendered))


if __name__ == "__main__":
    unittest.main()
