# covers: roles/web-app-pixelfed/** roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** roles/web-app-pixelfed/tests/integration/python/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest

from plugins.lookup.service_memory_mb import share_mb
from tests.integration.infrastructure.kubernetes._render import _templar, _text
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.kubernetes.compose import parse_env_file
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = "web-app-pixelfed"
ENV = PROJECT_ROOT / "roles" / ROLE / "templates" / "env" / "worker.j2"
CONTROL = 6
WORKERS = {
    "HORIZON_MAX_PROCESSES": 10,
    "HORIZON_FANOUT_MAX_PROCESSES": 6,
    "HORIZON_DELIVER_MAX_PROCESSES": 6,
    "HORIZON_MEDIA_MAX_PROCESSES": 4,
    "HORIZON_BACKGROUND_MAX_PROCESSES": 4,
}
IDLE_MB = {"0": 51, "1": 71}
JOB_MB = 256


def _needed_mb(env: dict[str, str]) -> int:
    """
    Args:
        env: the environment of the worker.

    Returns:
        What Horizon of Pixelfed v0.15.2 holds with every process it may start, by the
        measured size of an idle one, and one job at PHP's own limit.
    """
    settings = {**WORKERS, **env}
    workers = sum(int(settings[name]) for name in WORKERS)
    idle = IDLE_MB[env["PHP_OPCACHE_ENABLE"]]
    return (CONTROL + workers) * idle + JOB_MB - idle


class TestWorkerMemory(unittest.TestCase):
    def test_the_limit_holds_every_process_horizon_may_start(self) -> None:
        services = load_yaml_any(
            str(PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_SERVICES)
        )
        limit = share_mb(services["worker"]["mem_limit"], 1)
        for mode in (COMPOSE, SWARM, KUBERNETES):
            with self.subTest(mode):
                env = parse_env_file(_text(_templar(ROLE, 1, mode), ENV), str(ENV))
                self.assertLessEqual(_needed_mb(env), limit)


if __name__ == "__main__":
    unittest.main()
