# covers: roles/*/templates/**/*.conf.j2 roles/*/vars/main.yml
"""An nginx variable never holds the short name of a container.

nginx looks a name in a variable up through its ``resolver``, which knows no
search domains. Docker answers ``front``, the DNS of a cluster answers only
``front.<role>.svc.cluster.local``, and the request ends in a 502. The lookup
``container_host`` gives the name each mode needs.

A host the test cannot trace to a short name is left alone, such as the loop
variable of a template. So is a ``proxy_pass`` without a variable: nginx reads
that name at its start through the system.
"""

from __future__ import annotations

import re
import unittest
from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

if TYPE_CHECKING:
    from collections.abc import Mapping

ROLES = PROJECT_ROOT / "roles"
SET = re.compile(r"^\s*set\s+\$(\w+)\s+(.+?);\s*(?:#.*)?$", re.MULTILINE)
PASS = re.compile(
    r"\b(?:proxy|fastcgi|uwsgi|scgi|grpc)_pass\s+[\"']?(?:\w+://)?\$\{?(\w+)"
)
UPSTREAM = re.compile(r"^\s*upstream\s+(\S+)\s*\{", re.MULTILINE)
HOST = re.compile(r"^[\"']?(?!unix:)(?:\w+://)?((?:\{\{.*?\}\}|[^:/{\"'])+)")
EXPRESSION = re.compile(r"^\{\{\s*(.+?)\s*\}\}$")
SERVICE_NAME = re.compile(
    r"^(?:lookup\(\s*'config'.*\bservices\..*\.name'\s*\)|(?:.*\|\s*)?entity_name)$"
)
SHORT = re.compile(r"^[A-Za-z0-9_-]+$")


def _is_short(host: str, role_vars: Mapping[str, Any]) -> bool:
    """
    Args:
        host: the host part of the value, a literal or one Jinja expression.
        role_vars: ``vars/main.yml`` of the role.

    Returns:
        Whether the host ends in a literal without a dot or in the plain name
        of a service.
    """
    seen: set[str] = set()
    while expression := EXPRESSION.match(host):
        name = expression.group(1)
        if SERVICE_NAME.match(name):
            return True
        if name in seen or name not in role_vars:
            return False
        seen.add(name)
        host = str(role_vars[name])
    return bool(SHORT.match(host))


def findings(template: str, role_vars: Mapping[str, Any]) -> list[str]:
    """
    Args:
        template: the text of an nginx template.
        role_vars: ``vars/main.yml`` of its role.

    Returns:
        The variables that are passed to and hold a short name.
    """
    passed = PASS.findall(template)
    upstreams = UPSTREAM.findall(template)
    return [
        variable
        for variable, value in SET.findall(template)
        if variable in passed
        and (host := HOST.match(value))
        and host.group(1) not in upstreams
        and _is_short(host.group(1).strip(), role_vars)
    ]


class TestNginxVariableUpstreamHost(unittest.TestCase):
    def test_no_role_passes_to_a_short_name_in_a_variable(self) -> None:
        reported = []
        for path in sorted(ROLES.glob("*/templates/**/*.conf.j2")):
            role = ROLES / path.relative_to(ROLES).parts[0]
            role_vars = load_yaml_any(
                str(role / ROLE_FILE_VARS_MAIN), default_if_missing={}
            )
            reported += [
                f"{path.relative_to(PROJECT_ROOT)}: ${variable}"
                for variable in findings(read_text(str(path)), role_vars or {})
            ]
        self.assertEqual(
            reported,
            [],
            "name the container with lookup('container_host', <role>, <service>)",
        )

    def test_the_guard_reports_each_kind_of_short_name(self) -> None:
        role_vars = {
            "FRONT": "front",
            "APP": "{{ entity_name }}",
            "ENGINE": "{{ lookup('config', ENGINE_ID, 'services.engine.name') }}",
        }
        for value in (
            "http://whiteboard:{{ PORT }}",
            "http://{{ FRONT }}",
            "{{ APP }}:9000",
            "{{ application_id | entity_name }}:9000",
            '"{{ ENGINE }}:5000"',
        ):
            with self.subTest(value=value):
                text = f"set $up {value};\nproxy_pass $up;\n"
                self.assertEqual(findings(text, role_vars), ["up"])

    def test_the_guard_leaves_other_values_alone(self) -> None:
        role_vars = {"HOST": "{{ lookup('container_host', application_id, 'front') }}"}
        for value in (
            "http://{{ lookup('container_host', application_id, FRONT) }}:80",
            "http://{{ HOST }}:80",
            "https://app.example/ipcc",
            "{{ endpoint.upstream }}",
            "$http_origin",
            "unix:/run/php-fpm.sock",
        ):
            with self.subTest(value=value):
                text = f"set $up {value};\nproxy_pass $up;\n"
                self.assertEqual(findings(text, role_vars), [])
        for text in (
            "set $flag on;\n",
            "set $port 8080;\nproxy_pass http://127.0.0.1:$port;\n",
            "upstream api {\n}\nset $up api;\nproxy_pass http://$up;\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(findings(text, role_vars), [])


if __name__ == "__main__":
    unittest.main()
