# covers: roles/web-app-baserow/files/Dockerfile roles/web-app-baserow/templates/compose.yml.j2 roles/web-app-baserow/vars/main.yml plugins/** utils/** tests/integration/infrastructure/kubernetes/_render.py roles/web-app-baserow/tests/integration/python/fixtures/started.sh
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.integration.infrastructure.kubernetes._render import templated
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.docker.image.toolchain import DOCKERFILE, Instruction, stages
from utils.modes import COMPOSE, KUBERNETES
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-baserow"
STARTED = (
    PROJECT_ROOT / "roles/web-app-baserow/tests/integration/python/fixtures/started.sh"
)
PROGRAM = "caddy"
GIVEN = "user.granted"


def _build(mode: str) -> dict:
    """
    Args:
        mode: the deployment mode.

    Returns:
        How the compose file builds the image of Baserow in that mode.
    """
    model = load_yaml_str(templated(ROLE, ROLE_FILE_TEMPL_COMPOSE, mode))
    return model["services"]["baserow"]["build"]


def _stages() -> dict[str, list[Instruction]]:
    """
    Returns:
        The instructions of each stage of the build file, by its name.
    """
    return stages(read_text(str(PROJECT_ROOT / "roles" / ROLE / "files" / DOCKERFILE)))


class TestDockerfile(unittest.TestCase):
    def test_a_pod_starts_the_web_server_without_what_its_file_was_granted(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder, PROGRAM)
            shutil.copy(STARTED, program)
            try:
                os.setxattr(program, GIVEN, b"1")
            except OSError as error:
                self.skipTest(f"no attribute can be set on a file here: {error}")
            for step in _stages()[_build(KUBERNETES)["target"]]:
                if step.keyword == "RUN":
                    command = step.args.replace("/usr/bin/", f"{folder}/")
                    subprocess.run(["sh", "-c", command], check=True)
            self.assertEqual([], os.listxattr(program))
            started = subprocess.run([program], capture_output=True, check=True)
            self.assertEqual(b"started\n", started.stdout)
            self.assertEqual([PROGRAM], os.listdir(folder))

    def test_compose_builds_nothing_beyond_what_every_mode_shares(self) -> None:
        self.assertNotIn("target", _build(COMPOSE))
        found = _stages()
        [last] = found[[*found][-1]]
        start = found[_build(KUBERNETES)["target"]][0]
        self.assertEqual(last.args.split()[0], start.args.split()[0])


if __name__ == "__main__":
    unittest.main()
