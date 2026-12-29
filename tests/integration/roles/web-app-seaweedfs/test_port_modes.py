# covers: roles/web-app-seaweedfs/** roles/sys-svc-compose/templates/** roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import re
import unittest

from tests.integration.infrastructure.kubernetes import _render, _translate
from utils.cache.yaml import load_yaml_str
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-seaweedfs"
CONSOLE = "seaweedfs-console"
LISTEN = re.compile(r"\blisten (\d+)")
FIRST_FREE_PORT = "net.ipv4.ip_unprivileged_port_start"


class TestPortModes(unittest.TestCase):
    def test_the_pod_may_open_the_port_nginx_listens_on(self) -> None:
        _, text, refused = _translate.translate((ROLE, 0))
        self.assertEqual("", refused)
        kinds = {
            document["kind"]: document["spec"]
            for document in map(load_yaml_str, text.split("---\n"))
            if document["metadata"]["name"] == CONSOLE and "spec" in document
        }
        config = _render.templated(ROLE, "templates/nginx.conf.j2", KUBERNETES)
        (port,) = set(LISTEN.findall(config))
        granted = kinds["Deployment"]["template"]["spec"]["securityContext"]
        self.assertEqual([{"name": FIRST_FREE_PORT, "value": port}], granted["sysctls"])
        self.assertEqual(
            [int(port)], [one["port"] for one in kinds["Service"]["ports"]]
        )

    def test_compose_and_swarm_declare_no_port(self) -> None:
        for mode in (COMPOSE, SWARM):
            with self.subTest(mode):
                text = _render.templated(ROLE, ROLE_FILE_TEMPL_COMPOSE, mode)
                self.assertNotIn("expose", load_yaml_str(text)["services"][CONSOLE])


if __name__ == "__main__":
    unittest.main()
