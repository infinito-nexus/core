# covers: roles/web-app-kix/meta/services.yml roles/web-app-kix/templates/compose.yml.j2 utils/kubernetes/** plugins/lookup/container_healthcheck.py utils/docker/healthcheck/** tests/integration/infrastructure/kubernetes/_render.py tests/integration/infrastructure/kubernetes/_translate.py
from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes._translate import translate
from utils.cache.yaml import load_yaml_all_str

ROLE = "web-app-kix"
CHECKED = {
    "backend": "http://127.0.0.1:8080/healthcheck",
    "frontend": "http://127.0.0.1:3000/healthcheck",
    "proxy": "http://127.0.0.1:1234/health",
}


class TestAPodChecksWhatTheImageChecks(unittest.TestCase):
    def test_no_service_counts_as_ready_before_it_answers(self) -> None:
        for variant in range(3):
            _, text, refused = translate((ROLE, variant))
            self.assertEqual("", refused)
            pods = {
                item["metadata"]["name"]: item["spec"]["template"]["spec"]
                for item in load_yaml_all_str(text)
                if item["kind"] == "Deployment"
            }
            for service, address in CHECKED.items():
                with self.subTest(variant=variant, service=service):
                    (container,) = pods[service]["containers"]
                    self.assertIn("readinessProbe", container)
                    command = container["readinessProbe"]["exec"]["command"]
                    self.assertIn(address, " ".join(command))


if __name__ == "__main__":
    unittest.main()
