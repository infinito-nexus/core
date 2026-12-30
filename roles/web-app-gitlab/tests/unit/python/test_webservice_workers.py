"""How many Puma workers the webservice of GitLab starts.

The image starts its own number of workers per replica. The nodes of an HA
database carry the engines next to one replica each, so there the role spreads
the CPUs of one replica over all of them. Without an HA database the container
stays the one the image describes.
"""

from __future__ import annotations

import math
import unittest

import jinja2

from utils.cache.applications import get_application_defaults
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.applications.config import get
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-gitlab"
APPLICATION = "web-app-gitlab"
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
    "roles/svc-ai-mcp-adapter/templates/clients.yml.j2": "{% macro adapter_clients() %}{% endmacro %}",
}


def _cpus() -> str:
    return get(get_application_defaults(), APPLICATION, "services.webservice.cpus")


def _webservice_environment(form: str, replicas: int, shared: bool = True) -> dict:
    """Args:
        form: what ``lookup('db_instances')`` calls the form of PostgreSQL.
        replicas: the hosts of the group of GitLab in a swarm.
        shared: whether GitLab uses the central PostgreSQL.

    Returns:
        The environment the compose file gives the webservice.
    """

    def lookup(name, *args, **_kwargs):
        if name == "db_instances":
            return {"form": form}
        if name == "database":
            return {"shared": shared, "id": "svc-db-postgres"}[args[1]]
        if name == "config" and args[1] == "services.webservice.cpus":
            return _cpus()
        return ""

    env = jinja2.Environment(
        autoescape=jinja2.select_autoescape(default_for_string=False),
        loader=jinja2.DictLoader(INCLUDES),
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=jinja2.ChainableUndefined,
    )
    env.filters["bool"] = lambda value: str(value).lower() == "true"
    env.globals["lookup"] = lookup
    values = {
        "application_id": APPLICATION,
        "groups": {APPLICATION: [f"node-{number}" for number in range(replicas)]},
        "IS_SWARM_MODE": True,
        "GITLAB_NETWORK_BASE_URLS": [],
    }
    declared = load_yaml_str(read_text(ROLE / ROLE_FILE_VARS_MAIN))
    for name, value in declared.items():
        if name.startswith(("GITLAB_WEBSERVICE_", "GITLAB_DATABASE_HA")) or (
            name.endswith("_SERVICE_NAME")
        ):
            values[name] = env.from_string(str(value)).render(values)
    compose = env.from_string(read_text(ROLE / ROLE_FILE_TEMPL_COMPOSE))
    return load_yaml_str(compose.render(values))["services"]["webservice"][
        "environment"
    ]


class TestWebserviceWorkers(unittest.TestCase):
    def test_without_an_ha_database_the_image_decides(self):
        for case in (
            ("standalone", 1, True),
            ("standalone", 4, True),
            ("ha", 4, False),
        ):
            with self.subTest(case=case):
                self.assertNotIn("WORKER_PROCESSES", _webservice_environment(*case))

    def test_beside_an_ha_database_all_replicas_share_the_cpus_of_one(self):
        cpus = math.ceil(float(_cpus()))
        for replicas in (1, 2, 4):
            with self.subTest(replicas=replicas):
                environment = _webservice_environment("ha", replicas)
                workers = int(environment["WORKER_PROCESSES"])
                self.assertGreaterEqual(workers, 1)
                self.assertLessEqual(workers * replicas, max(cpus, replicas))


if __name__ == "__main__":
    unittest.main()
