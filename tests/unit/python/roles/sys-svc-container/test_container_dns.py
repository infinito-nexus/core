from __future__ import annotations

import unittest
from pathlib import Path

from ansible.errors import AnsibleError
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from plugins.lookup.service_resolvers import LookupModule
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str

BASE = "roles/sys-svc-container/templates/base.yml.j2"
DEPLOY = "roles/sys-svc-container/templates/deploy.yml.j2"
SERVICE = "services:\n  probe:\n    image: probe\n{% include '" + BASE + "' %}"


def _service(**variables) -> dict:
    context = {
        "application_id": "web-app-probe",
        "DOCKER_RESTART_POLICY": "always",
        "IS_COMPOSE_MODE": False,
        **variables,
    }

    def lookup(name: str, *terms, **_kwargs):
        if name == "service_resolvers":
            return LookupModule().run(list(terms), context)
        return {"compose_restart": "restart: always", "template": "logging: {}"}[name]

    environment = Environment(
        loader=DictLoader(
            {
                BASE: read_text(str(Path(PROJECT_ROOT) / BASE)),
                DEPLOY: "",
                "service": SERVICE,
            }
        ),
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["has_env"] = lambda _application_id: False
    environment.globals["lookup"] = lookup
    environment.globals["query"] = lambda *_args, **_kwargs: []
    rendered = environment.get_template("service").render(**context)
    return load_yaml_str(rendered)["services"]["probe"]


class TestContainerDns(unittest.TestCase):
    def test_container_dns_is_rendered_only_when_set(self) -> None:
        self.assertEqual(
            ["10.128.0.1", "10.128.0.2"],
            _service(container_dns=["10.128.0.1", "10.128.0.2"])["dns"],
        )
        self.assertNotIn("dns", _service(container_dns=[]))

    def test_an_undefined_or_malformed_container_dns_is_refused(self) -> None:
        for variables in ({}, {"container_dns": "10.128.0.1"}, {"container_dns": [""]}):
            with self.subTest(variables=variables), self.assertRaises(AnsibleError):
                _service(**variables)


if __name__ == "__main__":
    unittest.main()
