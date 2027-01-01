# covers: roles/sys-ctl-mtn-cert-renew/** roles/svc-prx-openresty/meta/services.yml
from __future__ import annotations

import re
import unittest

import jinja2

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

TEMPLATE = read_text(
    str(PROJECT_ROOT / "roles/sys-ctl-mtn-cert-renew/templates/systemctl.service.j2")
)
PROXY = load_yaml_any(
    str(PROJECT_ROOT / "roles/svc-prx-openresty" / ROLE_FILE_META_SERVICES)
)["openresty"]
RELOADED = """[Unit]
Description=Let's Encrypt renewal
OnFailure=alarm@%n.service

[Service]
Type=oneshot
ExecStart=/usr/bin/certbot renew --quiet --agree-tos
ExecStartPost=/bin/sh -c 'container exec openresty openresty -s reload'
"""


def lookup(name: str, _role: str, path: str) -> object:
    if name == "container_address":
        return path
    return PROXY[path.rpartition(".")[2]]


def unit(is_kubernetes: bool) -> str:
    environment = jinja2.Environment(
        trim_blocks=True,
        keep_trailing_newline=True,
        undefined=jinja2.StrictUndefined,
        autoescape=jinja2.select_autoescape(default_for_string=False),
    )
    environment.filters["entity_name"] = lambda name: name.rpartition("-")[2]
    return environment.from_string(TEMPLATE).render(
        IS_KUBERNETES_MODE=is_kubernetes,
        SYS_SERVICE_ON_FAILURE_COMPOSE="alarm@%n.service",
        LETSENCRYPT_LIVE_PATH="/etc/letsencrypt/live/",
        LETSENCRYPT_ARCHIVE_PATH="/etc/letsencrypt/archive/",
        CERT_RENEW_STATE="/var/lib/node/state.json",
        system_service_script_exec="/usr/bin/python3 /scripts/script.py",
        lookup=lookup,
    )


def limits() -> tuple[int, int]:
    """
    Returns:
        The seconds the unit gives the rollout, and the seconds systemd gives
        the whole program.
    """
    text = unit(is_kubernetes=True)
    return (
        int(re.search(r" --timeout (\d+) ", text)[1]),
        int(re.search(r"^TimeoutStopSec=(\d+)$", text, re.MULTILINE)[1]),
    )


class TestUnitText(unittest.TestCase):
    def test_compose_and_swarm_keep_their_unit(self) -> None:
        self.assertEqual(RELOADED, unit(is_kubernetes=False))

    def test_kubernetes_enters_no_container_and_keeps_the_alarm(self) -> None:
        text = unit(is_kubernetes=True)
        self.assertNotIn("container exec", text)
        self.assertIn("OnFailure=alarm@%n.service\n", text)
        self.assertIn(
            "ExecStopPost=/usr/bin/python3 /scripts/script.py "
            "--role svc-prx-openresty --workload openresty "
            "--folder /etc/letsencrypt/live/ --archive /etc/letsencrypt/archive/ ",
            text,
        )


if __name__ == "__main__":
    unittest.main()
