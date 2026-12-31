# covers: roles/web-app-baserow/meta/** roles/web-app-baserow/templates/** roles/web-app-baserow/vars/main.yml plugins/** utils/** tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/** roles/web-app-baserow/tests/integration/python/fixtures/**
from __future__ import annotations

import unittest
from pathlib import Path
from urllib.parse import urlsplit

from tests.integration.infrastructure.kubernetes._render import templated
from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.kubernetes.rights import declared_rights
from utils.modes import KUBERNETES
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-baserow"


class TestPodStart(StartCase, unittest.TestCase):
    role = ROLE
    service = "baserow"
    command = (str(Path(__file__).parent / "fixtures/start.sh"),)
    env = "templates/env.j2"

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        model = load_yaml_str(templated(ROLE, ROLE_FILE_TEMPL_COMPOSE, KUBERNETES))
        cls.composed = model["services"][cls.service]
        if "working_dir" in cls.composed:
            cls.folder = cls.composed["working_dir"]
        cls.files = {str(Path(cls.folder, "keep")): ""}

    @unprivileged
    def test_the_process_manager_starts_every_program_as_the_user_of_the_pod(
        self,
    ) -> None:
        _, done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        declared = load_yaml_any(
            str(PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_SERVICES)
        )
        user = declared_rights(ROLE, declared)[self.service].user
        self.assertEqual(done.stdout.strip(), str(user).split(":", maxsplit=1)[0])

    def test_the_pod_is_ready_when_the_port_of_its_service_answers(self) -> None:
        [url] = [
            part
            for part in self.composed["healthcheck"]["test"]
            if part.startswith("http://")
        ]
        [published] = self.composed["ports"]
        self.assertEqual(str(urlsplit(url).port), published.rsplit(":", maxsplit=1)[1])


if __name__ == "__main__":
    unittest.main()
