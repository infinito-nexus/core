# covers: roles/web-svc-cdn/templates/** roles/web-svc-cdn/vars/main.yml roles/web-svc-cdn/meta/** roles/sys-front-inj-all/templates/** roles/sys-svc-proxy/templates/** plugins/** utils/** tests/integration/infrastructure/kubernetes/_render.py
from __future__ import annotations

import re
import unittest

from tests.integration.infrastructure.kubernetes._render import ROLES, _templar, _text
from utils.cache.yaml import load_yaml_str
from utils.modes import COMPOSE, KUBERNETES
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-svc-cdn"
FEATURES = ("dashboard", "design", "javascript", "legal", "logout", "matomo")
UPSTREAM = re.compile(
    r'"(?P<service>[^".]+)\.(?P<space>[^".]+)\.svc[^":]*:(?P<port>\d+)"'
)


def _rendered(mode: str) -> tuple[str, dict]:
    """
    Args:
        mode: the deployment mode.

    Returns:
        The part of the vhost for the npm mirror, empty when the vhost has none,
        and the Compose document of the role.
    """
    templar = _templar(ROLE, 0, mode)
    templar.available_variables = {
        **templar.available_variables,
        "inj_enabled": dict.fromkeys(FEATURES, False),
        "service_provider": templar.available_variables["defaults_service_provider"],
    }
    vhost = _text(templar, ROLES / ROLE / "templates/proxy.conf.j2")
    _, _, mirror = vhost.partition("location /npm/")
    return (
        mirror.partition("}")[0],
        load_yaml_str(_text(templar, ROLES / ROLE / ROLE_FILE_TEMPL_COMPOSE)),
    )


class TestPodVhost(unittest.TestCase):
    def test_the_vhost_asks_the_pod_on_the_port_its_program_serves(self) -> None:
        mirror, model = _rendered(KUBERNETES)
        found = UPSTREAM.search(mirror)
        self.assertIsNotNone(found, mirror)
        self.assertEqual(ROLE, found["space"])
        service = model["services"][found["service"]]
        self.assertEqual(found["port"], service["command"][-1])
        self.assertEqual(
            [found["port"]], [port.rsplit(":", 1)[-1] for port in service["ports"]]
        )

    def test_the_front_proxy_serves_the_mirror_itself_outside_a_cluster(self) -> None:
        mirror, model = _rendered(COMPOSE)
        self.assertEqual("", mirror)
        self.assertNotIn("ports", model["services"]["build"])


if __name__ == "__main__":
    unittest.main()
