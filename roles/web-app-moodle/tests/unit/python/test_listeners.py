from __future__ import annotations

import unittest

from tests.utils.role.listeners import listen_targets, render_template

TEMPLATE = "roles/web-app-moodle/templates/nginx-moodle.conf.j2"


class TestListeners(unittest.TestCase):
    def test_a_host_without_ipv6_gets_no_ipv6_listener(self):
        for kernel_ipv6, targets in ((True, ["8080", "[::]:8080"]), (False, ["8080"])):
            with self.subTest(kernel_ipv6=kernel_ipv6):
                rendered = render_template(
                    TEMPLATE, kernel_ipv6=kernel_ipv6, MOODLE_NGINX_PORT=8080
                )
                self.assertEqual(targets, listen_targets(rendered))


if __name__ == "__main__":
    unittest.main()
