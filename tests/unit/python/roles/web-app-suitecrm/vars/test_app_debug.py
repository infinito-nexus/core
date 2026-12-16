from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import PROJECT_ROOT, read_text
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-suitecrm"


def app_debug(*, mode_debug: bool, swarm: bool) -> str:
    """
    Args:
        mode_debug: MODE_DEBUG of the inventory.
        swarm: whether the stack runs as a swarm service.

    Returns:
        The APP_DEBUG value the SuiteCRM container env file carries without SSO.
    """
    declared = DataLoader().load_from_file(
        str(ROLE / ROLE_FILE_VARS_MAIN), trusted_as_template=True
    )
    templar = Templar(
        loader=DataLoader(),
        variables={
            **declared,
            "MODE_DEBUG": mode_debug,
            "SUITECRM_SSO_ENABLED": False,
            "IS_SWARM_MODE": swarm,
        },
    )
    line = next(
        line
        for line in read_text(str(ROLE / "templates" / "env.j2")).splitlines()
        if line.startswith("APP_DEBUG=")
    )
    return str(templar.template(trust_as_template(line))).removeprefix("APP_DEBUG=")


class TestSymfonyDebugMode(unittest.TestCase):
    def test_a_swarm_service_never_rebuilds_its_container_per_request(self) -> None:
        self.assertEqual(
            app_debug(mode_debug=True, swarm=True),
            "0",
            "a swarm task mounts its extension config with a fresh mtime, so Symfony "
            "debug finds the shared container stale and every waiting request rebuilds "
            "it and races the asset warmer on the shared tree",
        )

    def test_a_compose_debug_deploy_keeps_symfony_debug(self) -> None:
        self.assertEqual(app_debug(mode_debug=True, swarm=False), "1")


if __name__ == "__main__":
    unittest.main()
