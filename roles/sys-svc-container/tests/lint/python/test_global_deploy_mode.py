import importlib
import unittest

from plugins.filter.resource_filter import resource_filter
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

_unit = importlib.import_module(
    "roles.sys-svc-container.tests.unit.python.test_global_deploy_mode"
)
render = _unit.render
constraints = _unit.constraints

ROLES = PROJECT_ROOT / "roles"


def placed_services():
    for meta in sorted(ROLES.glob(f"*/{ROLE_FILE_META_SERVICES}")):
        services = load_yaml_any(str(meta)) or {}
        for name, entry in services.items():
            if isinstance(entry, dict) and entry.get("placement"):
                yield meta.parent.parent.name, name, services


class TestGlobalDeployMode(unittest.TestCase):
    def test_every_other_placed_service_keeps_its_node_role_constraint(self):
        checked = 0
        for role, service, services in placed_services():
            replicas = resource_filter(
                {role: {"services": services}}, role, "replicas", service, ""
            )
            if str(replicas).strip() == "global":
                continue
            with self.subTest(role=role, service=service):
                rendered = render(role, service, services)
                self.assertIn(
                    f"node.role == {services[service]['placement']}",
                    constraints(rendered),
                )
                checked += 1
        self.assertGreater(checked, 20)


if __name__ == "__main__":
    unittest.main()
