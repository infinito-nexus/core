# covers: roles/sys-svc-compose/handlers/swarm.yml
# covers: roles/sys-svc-compose/files/python/swarm/mode_reset.py
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from typing import Any

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml, load_yaml_any

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "sys-svc-compose"
FIXTURES = Path(__file__).parent / "fixtures"
APP = "web-app-dashboard"
STACK = "dashboard"
STEPS = ("_swarm_mode_reset", "swarm_deploy_result")


def _steps() -> list[dict[str, Any]]:
    """Returns:
    The mode reset and the stack deploy of the role, as tasks of a play.
    """
    handlers = load_yaml_any(str(ROLE / "handlers" / "swarm.yml"))
    return [
        {key: value for key, value in handler.items() if key != "listen"}
        for handler in handlers
        if handler.get("register") in STEPS
    ]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestAFailedDeployAfterAModeReset(unittest.TestCase):
    def _deploy(self, live_mode: str, deploy_rc: int) -> tuple[dict, list[str]]:
        """Args:
            live_mode: the mode the running service has; the compose file
                wants a global one.
            deploy_rc: the exit code of the stack deploy.

        Returns:
            The play and every call of docker.
        """
        base = Path(tempfile.mkdtemp(prefix="mode-reset-"))
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        tools = base / "tools"
        tools.mkdir()
        shutil.copyfile(FIXTURES / "docker.sh", tools / "docker")
        (tools / "docker").chmod(0o755)
        lookups = base / "lookups"
        lookups.mkdir()
        (lookups / "compose_file_args.py").symlink_to(
            FIXTURES / "lookup" / "_compose_file_args.py"
        )
        (base / "files").symlink_to(ROLE / "files")
        instance = base / "compositions" / STACK
        instance.mkdir(parents=True)
        dump_yaml(
            instance / "compose.yml",
            {"services": {"web": {"deploy": {"mode": "global"}}}},
        )
        log = base / "docker.log"
        log.touch()
        with unittest.mock.patch.dict(
            os.environ,
            {
                "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
                "LIVE_MODE": live_mode,
                "DEPLOY_RC": str(deploy_rc),
                "DOCKER_LOG": str(log),
                "ANSIBLE_LOOKUP_PLUGINS": os.pathsep.join(
                    map(str, (lookups, PROJECT_ROOT / "plugins" / "lookup"))
                ),
            },
        ):
            play = play_with_fake_container(
                base,
                FIXTURES / "container.sh",
                _steps(),
                {
                    "application_id": APP,
                    "DIR_COMPOSITIONS": f"{base / 'compositions'}/",
                    "STACK_HOST": "localhost",
                    "swarm_stack_converge_retries": 60,
                },
            )
        return play, read_text(str(log)).splitlines()

    def test_the_removed_service_is_named(self) -> None:
        play, calls = self._deploy('{"Replicated":{"Replicas":1}}', 1)
        self.assertNotEqual(play["rc"], 0)
        self.assertIn(f"service rm {STACK}_web", calls)
        self.assertIn(f"until a deploy succeeds: {STACK}_web", play["output"])

    def test_a_failed_deploy_without_a_reset_names_none(self) -> None:
        play, calls = self._deploy('{"Global":{}}', 1)
        self.assertNotEqual(play["rc"], 0)
        self.assertNotIn(f"service rm {STACK}_web", calls)
        self.assertTrue(calls[-1].startswith("stack deploy "), calls)
        self.assertNotIn("gone until a deploy succeeds", play["output"])

    def test_a_deploy_that_succeeds_passes(self) -> None:
        play, calls = self._deploy('{"Replicated":{"Replicas":1}}', 0)
        self.assertEqual(play["rc"], 0, play["output"])
        self.assertTrue(calls[-1].startswith("stack deploy "))


if __name__ == "__main__":
    unittest.main()
