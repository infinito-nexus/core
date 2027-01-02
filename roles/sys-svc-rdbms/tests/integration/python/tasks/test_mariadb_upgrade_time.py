# covers: roles/sys-svc-rdbms/templates/services/mariadb.yml.j2 roles/svc-db-mariadb/meta/services.yml roles/svc-db-mariadb/templates/compose.yml.j2 roles/svc-db-mariadb/vars/main.yml group_vars/all/17_resource.yml
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

from tests.utils import PROJECT_ROOT
from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.yaml import load_yaml_any
from utils.docker.healthcheck.compose import timing_rank
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

from ._dedicated import FAKE_CONTAINER

OWN = PROJECT_ROOT / "roles/sys-svc-rdbms/templates/services/mariadb.yml.j2"
CLIENT = Path(__file__).parent / "fixtures" / "dedicated" / "mariadb.sh"
CENTRAL = "svc-db-mariadb"
ROLE = PROJECT_ROOT / "roles" / CENTRAL
LIMITS = PROJECT_ROOT / "group_vars/all/17_resource.yml"
APP = "web-app-matomo"
MODES = ("compose", "swarm")
PLATFORM = {
    "DOCKER_BIND_HOST": "127.0.0.1",
    "DOCKER_IN_CONTAINER": False,
    "DOCKER_LOG_LABEL": "application",
    "DOCKER_RESTART_POLICY": "unless-stopped",
    "RUNTIME": "host",
    "SOFTWARE_DOMAIN": "infinito.example",
    "SWARM_REGISTRY_PREFIX": "",
    "storage": {"backend": "local"},
    "applications": {
        APP: {"services": {"mariadb": {"enabled": True, "shared": False}}}
    },
}


def servers(run: Path) -> dict[tuple[str, str], dict[str, Any]]:
    """Args:
        run: a directory for this run alone.

    Returns:
        The service of an application's own MariaDB and the one of the central
        MariaDB, each as the stack of a Compose server and of a Swarm holds it.
    """
    (run / "roles").symlink_to(PROJECT_ROOT / "roles")
    stacks = [
        {"server": server, "source": str(source), "app": app, "mode": mode}
        for server, source, app in (
            ("own", OWN, APP),
            ("central", ROLE / ROLE_FILE_TEMPL_COMPOSE, CENTRAL),
        )
        for mode in MODES
    ]
    done = play_with_fake_container(
        run,
        FAKE_CONTAINER,
        [
            {
                "ansible.builtin.template": {
                    "src": "{{ item.source }}",
                    "dest": f"{run}/{{{{ item.server }}}}-{{{{ item.mode }}}}.yml",
                    "mode": "0600",
                    "lstrip_blocks": True,
                },
                "loop": stacks,
                "vars": {
                    **load_yaml_any(str(LIMITS)),
                    **load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN)),
                    "application_id": "{{ item.app }}",
                    "DEPLOYMENT_MODE": "{{ item.mode }}",
                    "compose_mode": "{{ item.mode }}",
                    "IS_COMPOSE_MODE": "{{ item.mode == 'compose' }}",
                },
            }
        ],
        {
            "DIR_COMPOSITIONS": f"{run}/compose/",
            "DIR_VAR_LIB": f"{run}/lib",
            **PLATFORM,
        },
    )
    if done["rc"]:
        raise AssertionError(done["output"])
    found = {}
    for stack in stacks:
        key = (stack["server"], stack["mode"])
        rendered = load_yaml_any(str(run / "{}-{}.yml".format(*key)))
        (found[key],) = rendered.get("services", rendered).values()
    return found


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestTheTimeAMariadbGetsToUpgrade(unittest.TestCase):
    rendered: ClassVar[dict[tuple[str, str], dict[str, Any]]]
    limit: ClassVar[int]

    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        meta = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
        cls.limit = meta["mariadb"]["upgrade"]["switch_seconds"]
        cls.rendered = servers(Path(tmp.name))

    def test_nobody_kills_it_before_the_deploy_gives_up(self) -> None:
        for server, service in self.rendered.items():
            check = service["healthcheck"]
            with self.subTest(server=server):
                patience = timing_rank(check["start_period"]) + (
                    check["retries"] * timing_rank(check["interval"])
                )
                self.assertGreater(patience, self.limit)
                self.assertGreaterEqual(timing_rank(check["start_period"]), self.limit)

    def test_whoever_stops_it_lets_the_upgrade_end(self) -> None:
        for server, service in self.rendered.items():
            with self.subTest(server=server):
                stop = timing_rank(service.get("stop_grace_period", "10s"))
                self.assertGreaterEqual(stop, self.limit)

    def probe(self, **env: str) -> int:
        """Args:
            env: the environment of the stand-in for the client.

        Returns:
            The exit code of the health check of an own server.
        """
        command = self.rendered["own", "compose"]["healthcheck"]["test"][1:]
        command = [word.replace("/usr/bin/mariadb", str(CLIENT)) for word in command]
        return subprocess.run(
            [word.replace("$$", "$") for word in command],
            env={
                "PATH": "/usr/bin:/bin",
                "MYSQL_USER": "matomo",
                "MYSQL_PASSWORD": "secret",
                **env,
            },
            capture_output=True,
            check=False,
        ).returncode

    def test_an_own_server_is_not_healthy_in_the_middle_of_its_upgrade(self) -> None:
        self.assertNotEqual(0, self.probe(UPGRADING="1"))

    def test_an_own_server_is_healthy_once_it_answers_the_application(self) -> None:
        self.assertEqual(0, self.probe())


if __name__ == "__main__":
    unittest.main()
