from __future__ import annotations

import unittest

from tests.utils.role.listeners import render_template
from utils.cache.yaml import load_yaml_str

TEMPLATE = "roles/web-app-gitlab/templates/config/shell-config.yml.j2"


class TestListeners(unittest.TestCase):
    def test_the_ssh_server_listens_on_a_family_the_kernel_serves(self):
        for kernel_ipv6, listen in ((True, "[::]:2222"), (False, "0.0.0.0:2222")):
            with self.subTest(kernel_ipv6=kernel_ipv6):
                rendered = render_template(
                    TEMPLATE,
                    kernel_ipv6=kernel_ipv6,
                    GITLAB_SSHD_PORT=2222,
                    lookup=lambda *_terms: {"target": "/key"},
                )
                self.assertEqual(listen, load_yaml_str(rendered)["sshd"]["listen"])


if __name__ == "__main__":
    unittest.main()
