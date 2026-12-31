# covers: roles/web-app-penpot/meta/services.yml roles/web-app-penpot/templates/compose.yml.j2 roles/web-app-penpot/vars/main.yml utils/kubernetes/** tests/integration/infrastructure/kubernetes/_render.py tests/integration/infrastructure/kubernetes/_translate.py
from __future__ import annotations

import unittest

from ansible.template import trust_as_template

from tests.integration.infrastructure.kubernetes._render import (
    KUBERNETES,
    _templar,
)
from tests.integration.infrastructure.kubernetes._translate import translate
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_all_str, load_yaml_any

ROLE = "web-app-penpot"
OWN_DATABASE = 1


class TestTheFrontendReachesTheOtherPods(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        _, text, refused = translate((ROLE, OWN_DATABASE))
        cls.refused = refused
        cls.found = {
            (item["kind"], item["metadata"]["name"]): item["spec"]
            for item in load_yaml_all_str(text)
            if "spec" in item
        }

    def setUp(self) -> None:
        self.assertEqual("", self.refused)

    def test_a_replaced_pod_keeps_the_address_nginx_looked_up_at_its_start(
        self,
    ) -> None:
        for service in ("backend", "exporter"):
            with self.subTest(service):
                spec = self.found["Service", service]
                self.assertNotEqual("None", spec.get("clusterIP"))

    def test_the_hook_of_the_role_groups_enters_the_pod_of_the_database(self) -> None:
        tasks = PROJECT_ROOT / "roles" / ROLE / "tasks" / "02_rbac.yml"
        (hook,) = load_yaml_any(str(tasks))
        named = _templar(ROLE, OWN_DATABASE, KUBERNETES).template(
            trust_as_template(hook["vars"]["rbac_sync_service_name"])
        )
        role, service = named.split("/")
        self.assertEqual(ROLE, role)
        self.assertIn(("Service", service), self.found)
        self.assertIn(("Deployment", service), self.found)

    def test_the_frontend_waits_for_no_name_the_cluster_does_not_know(self) -> None:
        pod = self.found["Deployment", "frontend"]["template"]["spec"]
        (container,) = pod["containers"]
        self.assertNotIn("command", container)
        self.assertNotIn("args", container)


if __name__ == "__main__":
    unittest.main()
