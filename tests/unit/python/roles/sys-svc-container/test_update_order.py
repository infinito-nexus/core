# covers: roles/sys-svc-container/** tests/unit/*/roles/sys-svc-container/** utils/** group_vars/** plugins/** library/** templates/** roles/web-app-openbao/vars/main.yml
import unittest
from pathlib import Path

from ansible.module_utils.parsing.convert_bool import boolean
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from plugins.filter.resource_filter import resource_filter
from plugins.filter.swarm.deploy import swarm_deploy, swarm_deploy_replicas
from utils import PROJECT_ROOT

TEMPLATES = Path(PROJECT_ROOT) / "roles" / "sys-svc-container" / "templates"

APPLICATION_ID = "web-app-openbao"

BASE = {
    "compose_mode": "swarm",
    "application_id": APPLICATION_ID,
    "service_name": "openbao",
    "db_instance": None,
    "SWARM_SERVICE_LABEL_SEED_WAIT": "infinito.seed_wait",
    "SWARM_SERVICE_LABEL_DB_ENDPOINT": "infinito.db_endpoint",
    "SWARM_NODE_LABEL_HOST_ID": "infinito.host_id",
    "SWARM_NODE_LABEL_STACK_HOST": "infinito.stack_host",
    "SANDBOX_NODE_LABEL": "infinito.sandbox",
    "RUNTIME": "local",
    "DOCKER_RESTART_POLICY": "unless-stopped",
    "RESOURCE_CPUS": "1",
    "RESOURCE_HOST_CPUS": "8",
    "RESOURCE_MEM_LIMIT": "1g",
    "RESOURCE_MEM_RESERVATION": "256m",
    "RESOURCE_PIDS_LIMIT": "512",
    "groups": {},
}


class TestUpdateOrder(unittest.TestCase):
    def _render(self, service_conf):
        applications = {APPLICATION_ID: {"services": {"openbao": service_conf}}}
        env = Environment(
            loader=FileSystemLoader(str(TEMPLATES)),
            trim_blocks=True,
            lstrip_blocks=False,
            undefined=StrictUndefined,
            autoescape=select_autoescape(),
        )
        env.filters["bool"] = boolean
        env.filters["resource_filter"] = resource_filter
        env.filters["swarm_restart_condition"] = lambda value: value
        env.filters["swarm_deploy"] = swarm_deploy
        env.filters["swarm_deploy_replicas"] = swarm_deploy_replicas

        def _lookup(name, *args, **kwargs):
            if name == "applications":
                return applications
            if name == "compose_replicas":
                return f"replicas: {args[0]}" if args else "replicas: 2"
            if name == "roles_with_placement":
                return []
            raise AssertionError(f"unexpected lookup: {name}")

        env.globals["lookup"] = _lookup
        return env.get_template("deploy.yml.j2").render(BASE)

    def _orders(self, rendered):
        lines = [line.strip() for line in rendered.splitlines()]
        return [line for line in lines if line.startswith("order:")]

    def test_a_declared_update_order_reaches_the_update_config(self):
        rendered = self._render({"update_order": "stop-first"})
        self.assertEqual(self._orders(rendered), ["order: stop-first"])

    def test_a_service_without_update_order_leaves_the_swarm_default(self):
        rendered = self._render({"replicas": 1})
        self.assertEqual(self._orders(rendered), [])


if __name__ == "__main__":
    unittest.main()
