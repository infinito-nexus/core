# covers: roles/web-svc-loki/** plugins/** utils/** group_vars/** tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py tests/integration/infrastructure/kubernetes/_translate.py tests/integration/infrastructure/kubernetes/_render.py tests/integration/infrastructure/kubernetes/fixtures/write_files.sh
from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes import _start
from tests.integration.infrastructure.kubernetes._render import templated
from tests.integration.infrastructure.kubernetes._translate import translate
from tests.utils.unprivileged import unprivileged
from utils.cache.yaml import load_yaml_all_str, load_yaml_str
from utils.modes import KUBERNETES
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-svc-loki"
STORAGE = "--storage.path="


class TestGateway(_start.StartCase, unittest.TestCase):
    role = ROLE
    service = "gateway"

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        model = load_yaml_str(templated(ROLE, ROLE_FILE_TEMPL_COMPOSE, KUBERNETES))
        (folder,) = (
            word.removeprefix(STORAGE)
            for word in model["services"][cls.service]["command"]
            if word.startswith(STORAGE)
        )
        cls.command = (_start.WRITE_FILES, f"{folder}/alloy_seed.json")
        cls.files = {f"{folder}/keep": ""}

    @unprivileged
    def test_the_gateway_writes_where_its_command_says(self) -> None:
        _, done = self.start()
        self.assertEqual((done.returncode, done.stdout), (0, "started\n"), done.stderr)


class TestLoki(unittest.TestCase):
    def test_the_image_without_a_shell_runs_nothing_but_loki(self) -> None:
        _, text, refused = translate((ROLE, 0))
        self.assertEqual(refused, "")
        (pod,) = (
            item["spec"]["template"]["spec"]
            for item in load_yaml_all_str(text)
            if item["kind"] == "Deployment" and item["metadata"]["name"] == "loki"
        )
        (loki,) = pod["containers"]
        self.assertNotIn(
            loki["image"], [step["image"] for step in pod.get("initContainers", ())]
        )


if __name__ == "__main__":
    unittest.main()
