# covers: roles/web-svc-cdn/tasks/** roles/web-svc-cdn/vars/main.yml roles/web-svc-cdn/templates/compose.yml.j2 roles/web-svc-cdn/meta/volumes.yml roles/web-svc-cdn/files/** plugins/** utils/** tests/integration/infrastructure/kubernetes/_render.py roles/web-app-dashboard/tests/integration/python/tasks/**
from __future__ import annotations

import importlib
import tempfile
import unittest
from pathlib import Path

from ansible.template import trust_as_template

from tests.integration.infrastructure.kubernetes._render import _templar, templated
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.kubernetes.folder import survey
from utils.modes import COMPOSE, KUBERNETES
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

_play = importlib.import_module(
    "roles.web-app-dashboard.tests.integration.python.tasks._play"
)

ROLE = "web-svc-cdn"
HOME = PROJECT_ROOT / "roles" / ROLE
COPY = "ansible.builtin.copy"


def _staged(mode: str) -> set[str]:
    """
    Args:
        mode: the deployment mode.

    Returns:
        The names of the files that the role copies for its container.
    """
    tasks = [
        {**task, COPY: {**task[COPY], "src": str(HOME / "files" / task[COPY]["src"])}}
        for task in load_yaml_any(str(HOME / "tasks/01_assets.yml"))
        if COPY in task
    ]
    with tempfile.TemporaryDirectory() as folder:
        given = {
            "applications": {ROLE: {}},
            "CDN_BUILD_SCRIPT_HOST": f"{folder}/build_assets.sh",
            "CDN_SERVE_SCRIPT_HOST": f"{folder}/serve_mirror.js",
        }
        _play.outcome(ROLE, tasks, mode, "build", given, "application_id")
        return {file.name for file in Path(folder).iterdir()}


@unittest.skipUnless(_play.PLAYBOOK.is_file(), f"{_play.PLAYBOOK} is required")
class TestPodScripts(unittest.TestCase):
    def test_every_file_the_container_mounts_was_copied_before(self) -> None:
        for mode in (COMPOSE, KUBERNETES):
            with self.subTest(mode):
                model = load_yaml_str(templated(ROLE, ROLE_FILE_TEMPL_COMPOSE, mode))
                mounted = {
                    Path(item["file"]).name for item in model["configs"].values()
                }
                self.assertEqual(mounted, _staged(mode))

    def test_a_pod_gets_the_folder_of_the_cdn_even_without_a_published_file(
        self,
    ) -> None:
        tasks = [
            {key: value for key, value in task.items() if key != "notify"}
            for task in load_yaml_any(str(HOME / "tasks/00_core.yml"))
            if "stack_host_copy" in task
        ]
        served, file = _templar(ROLE, 0, KUBERNETES).template(
            trust_as_template(
                "{{ [lookup('nginx', 'directories.data.cdn'), CDN_KEEP_FILE] }}"
            )
        )
        for mode, wanted in ((COMPOSE, 0), (KUBERNETES, 1)):
            with self.subTest(mode), tempfile.TemporaryDirectory() as folder:
                given = {
                    "applications": {ROLE: {}},
                    "IS_STACK_HOST": True,
                    "CDN_KEEP_FILE": str(Path(folder, Path(file).relative_to(served))),
                }
                _play.outcome(ROLE, tasks, mode, "build", given, "application_id")
                self.assertEqual(len(survey(Path(folder), 1024, [folder])), wanted)


if __name__ == "__main__":
    unittest.main()
