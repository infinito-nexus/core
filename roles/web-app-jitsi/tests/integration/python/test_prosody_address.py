# covers: roles/web-app-jitsi/** tests/integration/infrastructure/kubernetes/** utils/** group_vars/** plugins/** templates/** roles/**
from __future__ import annotations

import unittest
from urllib.parse import urlsplit

from tests.integration.infrastructure.kubernetes._render import templated
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.networks.kubernetes import DOMAIN
from utils.networks.proxy import container_host
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-jitsi"
NETWORKS = load_yaml(str(PROJECT_ROOT / "group_vars/all/08_networks.yml"))


class TestProsodyAddress(unittest.TestCase):
    def test_nginx_calls_an_open_port_of_the_role_by_a_name_it_can_resolve(
        self,
    ) -> None:
        for mode in (COMPOSE, SWARM, KUBERNETES):
            with self.subTest(mode):
                lines = templated(ROLE, "templates/env.j2", mode).splitlines()
                environment = dict(line.split("=", 1) for line in lines if "=" in line)
                called = urlsplit(environment["XMPP_BOSH_URL_BASE"])
                model = load_yaml_str(templated(ROLE, ROLE_FILE_TEMPL_COMPOSE, mode))
                opened = {
                    (container_host(ROLE, name, mode, NETWORKS[DOMAIN]), int(port))
                    for name, service in model["services"].items()
                    for port in service.get("expose", ())
                }
                self.assertIn((called.hostname, called.port), opened)


if __name__ == "__main__":
    unittest.main()
