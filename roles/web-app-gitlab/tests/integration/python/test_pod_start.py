# covers: roles/web-app-gitlab/meta/services.yml roles/web-app-gitlab/meta/volumes.yml roles/web-app-gitlab/templates/config/gitlab.yml.j2 roles/sys-svc-compose/files/shell/kubernetes/fill_volumes.sh tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-gitlab/tests/integration/python/fixtures/**
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._render import templated
from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged
from utils.cache.yaml import load_yaml_str
from utils.modes import COMPOSE, KUBERNETES, SWARM

ROLE = "web-app-gitlab"
FIXTURES = Path(__file__).parent / "fixtures"
SETTINGS = "templates/config/gitlab.yml.j2"
WRITABLE = "/srv/gitlab/tmp/"
MADE_AT_START = ("workhorse", "gitlab_kas", "service_ping")


class ServiceCase(StartCase):
    role = ROLE
    command = (str(FIXTURES / "rails.sh"),)
    files: ClassVar[dict[str, str]] = {"/srv/gitlab/config.ru": "of the image\n"}

    @unprivileged
    def test_what_the_image_writes_at_its_start_is_open_to_the_user_of_the_pod(
        self,
    ) -> None:
        _, done = self.start()
        self.assertEqual(
            (0, "of the image\n"), (done.returncode, done.stdout), done.stderr
        )


class TestWebserviceRights(ServiceCase, unittest.TestCase):
    service = "webservice"
    command = (str(FIXTURES / "puma.sh"),)


class TestSidekiqRights(ServiceCase, unittest.TestCase):
    service = "sidekiq"


class TestMigrationsRights(ServiceCase, unittest.TestCase):
    service = "migrations"


class TestWorkhorseRights(ServiceCase, unittest.TestCase):
    service = "workhorse"
    command = (str(FIXTURES / "workhorse.sh"),)
    files: ClassVar[dict[str, str]] = {
        "/srv/gitlab/public/index.html": "of the image\n"
    }


class TestGitalyRights(ServiceCase, unittest.TestCase):
    service = "gitaly"
    command = (str(FIXTURES / "gitaly.sh"),)
    files: ClassVar[dict[str, str]] = {"/etc/gitaly/gitconfig": "of the image\n"}


class TestShellRights(ServiceCase, unittest.TestCase):
    service = "shell"
    command = (str(FIXTURES / "shell.sh"),)
    files: ClassVar[dict[str, str]] = {"/srv/gitlab-shell/VERSION": "of the image\n"}


class TestTheSecretsRailsMakesAtItsStart(unittest.TestCase):
    def test_a_pod_keeps_them_in_a_folder_it_may_write(self) -> None:
        given = load_yaml_str(templated(ROLE, SETTINGS, KUBERNETES))["production"]
        for name in MADE_AT_START:
            with self.subTest(name):
                self.assertEqual(WRITABLE, given[name]["secret_file"][: len(WRITABLE)])

    def test_compose_and_swarm_leave_them_where_the_image_puts_them(self) -> None:
        for mode in (COMPOSE, SWARM):
            with self.subTest(mode=mode):
                given = load_yaml_str(templated(ROLE, SETTINGS, mode))["production"]
                self.assertEqual(set(), set(MADE_AT_START) & set(given))


if __name__ == "__main__":
    unittest.main()
