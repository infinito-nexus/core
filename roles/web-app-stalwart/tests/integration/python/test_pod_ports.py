# covers: roles/web-app-stalwart/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import re
import unittest

from tests.integration.infrastructure.kubernetes import _render
from utils.cache.yaml import load_yaml_str
from utils.modes import KUBERNETES
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-stalwart"
TEMPLATES = _render.ROLES / ROLE / "templates"


def _declared(service: dict) -> set[int]:
    published = {
        str(item).rsplit(":", 1)[-1].partition("/")[0]
        for item in service.get("ports", ())
    }
    return {int(port) for port in published | set(map(str, service.get("expose", ())))}


class TestPodPorts(unittest.TestCase):
    def test_every_port_the_role_dials_between_its_pods_is_declared(self) -> None:
        for provider in (True, False):
            with self.subTest(sends_the_mail_of_all_roles=provider):
                templar = _render._templar(ROLE, 1, KUBERNETES)
                templar.available_variables = {
                    **templar.available_variables,
                    "STALWART_ACTIVE_PROVIDER": provider,
                }
                compose = _render.ROLES / ROLE / ROLE_FILE_TEMPL_COMPOSE
                services = load_yaml_str(_render._text(templar, compose))["services"]
                webmail = _render._text(templar, TEMPLATES / "env/webmail.j2")
                milter = _render._text(templar, TEMPLATES / "clamav-milter.conf.j2")
                submission = _render._text(
                    templar, TEMPLATES / "jmap/listener/create.json.j2"
                )
                for dialled in (
                    re.findall(r"ROUNDCUBEMAIL_\w+_PORT=(\d+)", webmail),
                    re.findall(r"\[::\]:(\d+)", submission),
                ):
                    self.assertTrue(dialled)
                    self.assertLessEqual(
                        set(map(int, dialled)), _declared(services["stalwart"])
                    )
                asked = re.findall(r"^MilterSocket inet:(\d+)$", milter, re.MULTILINE)
                self.assertEqual(set(map(int, asked)), _declared(services["clamav"]))


if __name__ == "__main__":
    unittest.main()
