# covers: roles/svc-db-postgres/tests/e2e/cli/** roles/svc-db-postgres/templates/test.env.j2 roles/svc-db-postgres/filter_plugins/postgres_kubernetes.py roles/svc-db-postgres/vars/main.yml utils/roles/db/cloudnativepg/**
from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.integration.infrastructure.kubernetes._render import (
    ROLES,
    _templar,
    _text,
)
from utils.modes import KUBERNETES

ROLE = "svc-db-postgres"
SCRIPT = ROLES / ROLE / "tests/e2e/cli/test.sh"
KUBECTL = Path(__file__).parent / "fixtures/cluster"


def _rendered(*, is_stack_host: bool) -> dict[str, str]:
    """
    Args:
        is_stack_host: whether the test runs on the host that asks the cluster.

    Returns:
        What the command test gets on Kubernetes.
    """
    templar = _templar(ROLE, 0, KUBERNETES)
    templar.available_variables = {
        **templar.available_variables,
        "CLI_LOCAL_CID": "",
        "IS_STACK_HOST": is_stack_host,
    }
    text = _text(templar, ROLES / ROLE / "templates/test.env.j2")
    pairs = (word.partition("=") for word in shlex.split(text))
    return {name: value for name, _, value in pairs}


class TestSignIn(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.given = _rendered(is_stack_host=True)

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        shutil.copy(KUBECTL / "kubectl", self.folder / "kubectl")
        (self.folder / "kubectl").chmod(0o700)

    def _run(self, given: dict[str, str], **state: Any) -> tuple[int, str]:
        """
        Args:
            given: the variables of the test.
            state: what the cluster says or holds other than usual.
        """
        usual = {"objects": [], "held": [], "said": f"{ROLE}-sign-in|f"}
        cluster = self.folder / "cluster.json"
        cluster.write_text(json.dumps({**usual, **state}))
        done = subprocess.run(
            ["bash", str(SCRIPT)],
            env={
                "PATH": f"{self.folder}:/usr/local/bin:/usr/bin:/bin",
                "CLUSTER": str(cluster),
                "RETRIES": "1",
                **given,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode, done.stdout + done.stderr

    def _left(self) -> list[dict[str, Any]]:
        text = (
            self.folder / "cluster.json"
        ).read_text()  # nocheck: cache-read  the script changes it
        return json.loads(text)["objects"]

    def test_a_consumer_signs_in_and_leaves_nothing_behind(self) -> None:
        code, said = self._run(self.given)
        self.assertEqual(0, code, said)
        self.assertEqual([], self._left())

    def test_an_answer_of_a_replica_or_of_another_login_is_a_failure(self) -> None:
        for answer in (f"{ROLE}-sign-in|t", "postgres|f"):
            with self.subTest(answer):
                code, said = self._run(self.given, said=answer)
                self.assertEqual(1, code, said)
                self.assertEqual([], self._left())

    def test_a_client_without_an_answer_is_a_failure(self) -> None:
        code, said = self._run(self.given, said="")
        self.assertEqual(1, code, said)
        self.assertEqual([], self._left())

    def test_what_a_broken_run_left_is_removed_before(self) -> None:
        older = _rendered(is_stack_host=True)
        self.assertNotEqual(older["SIGN_IN_LOGIN_B64"], self.given["SIGN_IN_LOGIN_B64"])
        self._run(older, held=["Namespace", "Database", "DatabaseRole"])
        left = self._left()
        self.assertNotEqual([], left)
        code, said = self._run(self.given, objects=left)
        self.assertEqual(0, code, said)
        self.assertEqual([], self._left())

    def test_a_login_that_stays_is_a_failure(self) -> None:
        code, said = self._run(self.given, held=["DatabaseRole"])
        self.assertNotEqual(0, code, said)

    def test_only_the_stack_host_asks_the_cluster(self) -> None:
        given = _rendered(is_stack_host=False)
        code, said = self._run(given, held=["Namespace"], said="")
        self.assertEqual(0, code, said)


if __name__ == "__main__":
    unittest.main()
