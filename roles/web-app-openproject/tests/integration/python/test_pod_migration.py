# covers: roles/web-app-openproject/tasks/02_migrate.yml roles/web-app-openproject/tasks/02_migrate/run.yml roles/web-app-openproject/vars/main.yml roles/web-app-openproject/meta/services.yml roles/web-app-openproject/templates/compose.yml.j2 roles/sys-svc-container/files/** utils/kubernetes/** tests/integration/infrastructure/kubernetes/_tasks.py tests/integration/infrastructure/kubernetes/fixtures/container.sh tests/integration/infrastructure/kubernetes/_render.py tests/integration/infrastructure/kubernetes/_translate.py
from __future__ import annotations

import json
import unittest

from ansible.template import trust_as_template

from tests.integration.infrastructure.kubernetes._render import _templar, render
from tests.integration.infrastructure.kubernetes._tasks import PLAYBOOK, outcome
from tests.integration.infrastructure.kubernetes._translate import translate
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_all_str, load_yaml_any, load_yaml_str
from utils.modes import COMPOSE, KUBERNETES

ROLE = "web-app-openproject"
OWN_DATABASE = 1
TASKS = PROJECT_ROOT / "roles" / ROLE / "tasks" / "02_migrate.yml"


class TestTheImageThatMigratedTheSchema(unittest.TestCase):
    def ask(self, mode: str):
        (read,) = [
            task
            for task in load_yaml_any(str(TASKS))
            if task.get("register") == "openproject_web_image"
        ]
        target = "openproject-web" if mode == COMPOSE else f"{ROLE}/web"
        given = {
            "OPENPROJECT_WEB_LOCAL_CID": target,
            "OPENPROJECT_WEB_HOST_NODE": "localhost",
        }
        return outcome(ROLE, "web", [read], mode, given)

    @unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
    def test_a_pod_answers_the_question_for_the_image(self) -> None:
        run = self.ask(KUBERNETES)
        self.assertEqual(0, run.code, run.log)

    @unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
    def test_a_container_is_asked_for_the_id_of_its_image(self) -> None:
        self.assertEqual(
            [
                "container inspect --type container --format {{.Image}} openproject-web",
            ],
            self.ask(COMPOSE).calls,
        )

    def test_the_answer_of_each_mode_names_the_image(self) -> None:
        containers = [
            {"name": "beside", "image": "other:1"},
            {"name": "web", "image": "registry/app@sha256:1"},
        ]
        workload = {"spec": {"template": {"spec": {"containers": containers}}}}
        for mode, answer, wanted in (
            (KUBERNETES, json.dumps(workload), "registry/app@sha256:1"),
            (COMPOSE, "sha256:2\n", "sha256:2"),
        ):
            with self.subTest(mode):
                templar = _templar(ROLE, OWN_DATABASE, mode)
                templar.available_variables = {
                    **templar.available_variables,
                    "openproject_web_image": {"stdout": answer},
                }
                found = templar.template(
                    trust_as_template("{{ OPENPROJECT_WEB_IMAGE_ID }}")
                )
                self.assertEqual(wanted, found)


class TestThePodsOfTheRole(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        _, text, cls.refused = translate((ROLE, OWN_DATABASE))
        cls.containers = {
            container["name"]: container
            for item in load_yaml_all_str(text)
            if item["kind"] in ("Deployment", "Job")
            for container in item["spec"]["template"]["spec"]["containers"]
        }

    def setUp(self) -> None:
        self.assertEqual("", self.refused)

    def test_the_proxy_alone_gets_the_capabilities_its_service_asks_for(self) -> None:
        _, _, result = render((ROLE, OWN_DATABASE))
        asked = load_yaml_str(result["text"])["services"]["proxy"]["cap_add"]
        added = {
            name: container["securityContext"]["capabilities"].get("add", [])
            for name, container in self.containers.items()
        }
        self.assertEqual(asked, added.pop("proxy"))
        self.assertEqual({}, {name: names for name, names in added.items() if names})


if __name__ == "__main__":
    unittest.main()
