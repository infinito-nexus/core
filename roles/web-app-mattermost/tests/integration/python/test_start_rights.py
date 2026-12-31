# covers: roles/web-app-mattermost/meta/services.yml roles/web-app-mattermost/meta/users.yml roles/web-app-mattermost/meta/volumes.yml roles/svc-ai-mcp-adapter/meta/users.yml tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-mattermost/tests/integration/python/fixtures/start.sh
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.kubernetes.rights import declared_rights
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_USERS

ROLE = "web-app-mattermost"
ROLES = PROJECT_ROOT / "roles"
ACCOUNTS = {
    "mattermost": (ROLE, "mattermost"),
    "mattermostmcp": ("svc-ai-mcp-adapter", "adapter"),
}


class TestStartRights(StartCase, unittest.TestCase):
    role = ROLE
    service = "mattermost"
    command = (str(Path(__file__).parent / "fixtures" / "start.sh"),)
    env = "templates/env.j2"
    files: ClassVar[dict[str, str]] = {
        "/mattermost/client/main.js": "the client of the image\n",
        "/mattermost/client/root.html": "root of the image\n",
    }

    @unprivileged
    def test_the_server_rewrites_its_start_page_beside_the_files_of_the_image(
        self,
    ) -> None:
        image, done = self.start()
        self.assertEqual(
            (0, "the client of the image\n"),
            (done.returncode, done.stdout),
            done.stderr,
        )
        page = image.root / "mattermost/client/root.html"
        self.assertNotEqual("root of the image\n", read_text(str(page)))

    def test_each_pod_runs_as_the_account_its_image_is_built_for(self) -> None:
        services = load_yaml_any(str(ROLES / ROLE / ROLE_FILE_META_SERVICES))
        rights = declared_rights(ROLE, services)
        for service, (role, name) in ACCOUNTS.items():
            with self.subTest(service):
                account = load_yaml_any(str(ROLES / role / ROLE_FILE_META_USERS))[name]
                self.assertEqual(
                    f"{account['uid']}:{account['gid']}", rights[service].user
                )


if __name__ == "__main__":
    unittest.main()
