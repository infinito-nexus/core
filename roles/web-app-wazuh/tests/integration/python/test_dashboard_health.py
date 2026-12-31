from __future__ import annotations

import subprocess
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest.mock import patch

from ansible.plugins.filter.core import FilterModule
from jinja2 import DictLoader, Environment, select_autoescape

from plugins.lookup import container_healthcheck
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE

APP = "web-app-wazuh"
ROLE = PROJECT_ROOT / "roles" / APP
CONSOLE = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))["console"]


def _dashboard(*, compose: bool, port: int) -> dict:
    """
    Args:
        compose: whether the node deploys in compose mode, else in swarm mode.
        port: the port the dashboard listens on.

    Returns:
        The dashboard service of the rendered compose.yml.
    """
    declared = {
        "services.console.healthcheck": CONSOLE.get("healthcheck"),
        "services.console.ports.internal.http": port,
    }
    config = SimpleNamespace(run=lambda terms, **_: [declared[terms[1]]])
    environment = Environment(
        loader=DictLoader(
            {
                "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
                "roles/sys-svc-container/templates/base.yml.j2": "",
            }
        ),
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
        autoescape=select_autoescape(default_for_string=False),
    )

    def lookup(name: str, *terms, **_kwargs) -> str:
        if (name, *terms) != ("container_healthcheck", "console"):
            return ""
        return container_healthcheck.LookupModule().run(
            list(terms), variables={"application_id": APP}
        )[0]

    environment.globals["lookup"] = lookup
    environment.filters["bool"] = FilterModule().filters()["bool"]
    with patch.object(
        container_healthcheck,
        "lookup_loader",
        SimpleNamespace(get=lambda *_args, **_kwargs: config),
    ):
        rendered = environment.from_string(
            read_text(str(ROLE / ROLE_FILE_TEMPL_COMPOSE))
        ).render(
            application_id=APP,
            IS_COMPOSE_MODE=compose,
            WAZUH_ALERTMANAGER_ENABLED=False,
        )
    return load_yaml_str(rendered)["services"]["dashboard"]


class _Dashboard(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(self.server.status)
        self.end_headers()

    def log_message(self, *_args) -> None:
        pass


class TestTheDashboardIsHealthyOnceItServes(unittest.TestCase):
    def _healthy(self, status: int) -> bool:
        """
        Args:
            status: what the dashboard answers on ``/``.

        Returns:
            Whether the probe of the compose service calls the container healthy.
        """
        with HTTPServer(("127.0.0.1", 0), _Dashboard) as server:
            server.status = status
            threading.Thread(target=server.serve_forever, daemon=True).start()
            service = _dashboard(compose=True, port=server.server_port)
            argv = service["healthcheck"]["test"][1:]
            verdict = subprocess.run(argv, capture_output=True, check=False)
            server.shutdown()
        return verdict.returncode == 0

    def test_the_startup_checks_keep_it_unhealthy(self) -> None:
        self.assertFalse(self._healthy(503))

    def test_the_redirect_to_its_start_page_makes_it_healthy(self) -> None:
        self.assertTrue(self._healthy(302))

    def test_a_swarm_deploy_does_not_wait_for_it(self) -> None:
        self.assertNotIn(
            "healthcheck",
            _dashboard(compose=False, port=CONSOLE["ports"]["internal"]["http"]),
            "the role hands the indexer a rotated kibanaserver password after the "
            "stack converged, and the dashboard answers 503 until then",
        )


if __name__ == "__main__":
    unittest.main()
