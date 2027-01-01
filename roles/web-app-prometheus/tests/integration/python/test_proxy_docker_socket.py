# covers: roles/web-app-prometheus/templates/** roles/svc-prx-openresty/** plugins/** utils/** group_vars/** tests/integration/infrastructure/kubernetes/_render.py tests/integration/infrastructure/kubernetes/runtime.yml

from __future__ import annotations

import re
import unittest

from ansible.template import trust_as_template

from tests.integration.infrastructure.kubernetes._render import _templar, templated
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.networks.proxy import REVERSE_PROXY_APPLICATION_ID
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-prometheus"
CONF = "templates/nginx/prometheus.conf.j2"
POLLED = "DOCKER_HEALTH_POLLED="


def _mounted(mode: str) -> set[str]:
    """
    Args:
        mode: the deployment mode.

    Returns:
        The paths that the container of the front proxy gets from outside.
    """
    text = templated(REVERSE_PROXY_APPLICATION_ID, ROLE_FILE_TEMPL_COMPOSE, mode)
    (proxy,) = load_yaml_str(text)["services"].values()
    return {volume.split(":")[1] for volume in proxy["volumes"]}


def _told(mode: str) -> str:
    """
    Args:
        mode: the deployment mode.

    Returns:
        What the browser test learns about the health of containers.
    """
    file = PROJECT_ROOT / "roles" / ROLE / "templates/playwright.env.j2"
    (line,) = (
        line for line in read_text(str(file)).splitlines() if line.startswith(POLLED)
    )
    return _templar(ROLE, 0, mode).template(trust_as_template(line))


class TestProxyDockerSocket(unittest.TestCase):
    def test_the_proxy_asks_docker_only_where_it_has_the_socket(self) -> None:
        for mode in (COMPOSE, SWARM, KUBERNETES):
            with self.subTest(mode):
                conf = templated(ROLE, CONF, mode)
                asked = set(re.findall(r'"unix:([^"]+)"', conf))
                shown = "nginx_docker_health_entries" in conf
                self.assertEqual(asked - _mounted(mode), set())
                self.assertEqual(
                    (shown, _told(mode)),
                    (bool(asked), f"{POLLED}{str(bool(asked)).lower()}"),
                )

    def test_the_proxy_asks_docker_outside_a_cluster(self) -> None:
        self.assertIn("unix:/var/run/docker.sock", templated(ROLE, CONF, COMPOSE))


if __name__ == "__main__":
    unittest.main()
