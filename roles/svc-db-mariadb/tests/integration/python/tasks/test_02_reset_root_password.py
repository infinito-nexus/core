from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles" / "svc-db-mariadb"
RESET = "02_reset_root_password.yml"
FAKE_CONTAINER = Path(__file__).parent / "fixtures" / "root_login_container.sh"
STARTING = "ERROR 2002 (HY000): Can't connect to server on '127.0.0.1' (111)\n"
DENIED = "ERROR 1045 (28000): Access denied for user 'root'@'localhost'\n"
LOGIN_TRIES = 2
VARIABLES = {
    "role_path": str(ROLE),
    "STACK_HOST": "localhost",
    "IS_COMPOSE_MODE": True,
    "IS_SWARM_MODE": False,
    "MASK_CREDENTIALS_IN_LOGS": True,
    "MARIADB_ALLOW_RESET_WITHOUT_PREVIOUS": True,
    "MARIADB_CONTAINER_ADDRESS": "mariadb",
    "MARIADB_EXPOSE_LOCAL": False,
    "MARIADB_HA": False,
    "MARIADB_NAME": "mariadb",
    "MARIADB_RECOVERY_IMAGE": "mariadb:13.1",
    "MARIADB_RECOVERY_NAME": "mariadb-recovery",
    "MARIADB_ROOT_PWD": "unused",
    "MARIADB_VOLUME": "mariadb_data",
    "application_id": "svc-db-mariadb",
}


def _login_tasks() -> list[dict[str, Any]]:
    """Returns:
    The root login tasks of 00_core.yml, from the block that may reset the
    password on, with every wait cut down to ``LOGIN_TRIES`` tries in a row.
    """
    core = load_yaml_any(str(ROLE / "tasks" / "00_core.yml"))
    first = next(
        index
        for index, task in enumerate(core)
        if any(nested.get("include_tasks") == RESET for nested in task.get("block", []))
    )
    tasks = copy.deepcopy(core[first:])
    for task in [*tasks[0]["block"], *tasks]:
        if "until" in task:
            task.update(retries=LOGIN_TRIES - 1, delay=0)
    return tasks


def _run(base: Path, refusal: str, refusals: int) -> dict[str, Any]:
    """Args:
        base: an empty directory for this run.
        refusal: what the client prints when a login fails.
        refusals: how many logins fail before one succeeds.

    Returns:
        The run and the ``verbs`` of its container calls other than logins.
    """
    (base / "refusal").write_text(refusal, encoding="utf-8")
    (base / "refusals").write_text(f"{refusals}\n", encoding="utf-8")
    (base / RESET).symlink_to(ROLE / "tasks" / RESET)
    (base / "roles").symlink_to(ROLE.parent)
    run = play_with_fake_container(base, FAKE_CONTAINER, _login_tasks(), VARIABLES)
    return {**run, "verbs": [call[0] for call in run["calls"]]}


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestOnlyARefusedPasswordIsReset(unittest.TestCase):
    runs: ClassVar[dict[str, dict[str, Any]]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for name, scenario in {
                "slow": (STARTING, LOGIN_TRIES),
                "dead": (STARTING, 10 * LOGIN_TRIES),
                "denied": (DENIED, 1),
            }.items():
                base = Path(tmp) / name
                base.mkdir()
                cls.runs[name] = _run(base, *scenario)

    def test_a_server_that_starts_slowly_is_not_stopped(self) -> None:
        run = self.runs["slow"]
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual([], run["verbs"])

    def test_a_server_that_never_answers_fails_the_deploy_untouched(self) -> None:
        run = self.runs["dead"]
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertEqual([], run["verbs"])

    def test_a_refused_password_is_reset(self) -> None:
        run = self.runs["denied"]
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual(["stop", "rm", "run", "reset", "rm", "start"], run["verbs"])


if __name__ == "__main__":
    unittest.main()
