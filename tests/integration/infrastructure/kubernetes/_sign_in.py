"""The command test of a central engine against a stand-in for the cluster."""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from tests.integration.infrastructure.kubernetes._render import (
    ROLES,
    _templar,
    _text,
)
from utils.modes import KUBERNETES

SHARED = ROLES / "test-e2e-cli/files/shared"
KUBECTL = "svc-db-postgres/tests/integration/python/files/fixtures/cluster/kubectl"


def rendered(role: str, *, is_stack_host: bool) -> dict[str, str]:
    """
    Args:
        role: the role id of the engine.
        is_stack_host: whether the test runs on the host that asks the cluster.

    Returns:
        What the command test gets on Kubernetes.
    """
    templar = _templar(role, 0, KUBERNETES)
    templar.available_variables = {
        **templar.available_variables,
        "CLI_LOCAL_CID": "",
        "IS_STACK_HOST": is_stack_host,
    }
    text = _text(templar, ROLES / role / "templates/test.env.j2")
    pairs = (word.partition("=") for word in shlex.split(text))
    return {name: value for name, _, value in pairs}


class SignIn:
    """
    Args:
        ROLE: the role id of the engine.
        PROGRAMS: the stand-ins below ``roles``.
        ANSWER: what a client says that reached the writer with its own login.
        OTHERS: what one says that reached a replica, or has another login.
    """

    ROLE: str
    PROGRAMS: tuple[str, ...]
    ANSWER: str
    OTHERS: tuple[str, ...]

    @classmethod
    def setUpClass(cls) -> None:
        cls.given = rendered(cls.ROLE, is_stack_host=True)

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        shutil.copytree(ROLES / self.ROLE / "tests/e2e/cli", self.folder / "test")
        shutil.copytree(SHARED, self.folder / "test/shared")
        for program in self.PROGRAMS:
            copy = self.folder / Path(program).name
            shutil.copy(ROLES / program, copy)
            copy.chmod(0o700)

    def _run(self, given: dict[str, str], **state: Any) -> tuple[int, str]:
        """
        Args:
            given: the variables of the test.
            state: what the cluster says or holds other than usual.
        """
        usual = {"objects": [], "held": [], "said": self.ANSWER}
        cluster = self.folder / "cluster.json"
        cluster.write_text(json.dumps({**usual, **state}))
        done = subprocess.run(
            ["bash", str(self.folder / "test/test.sh")],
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
        for answer in self.OTHERS:
            with self.subTest(answer):
                code, said = self._run(self.given, said=answer)
                self.assertEqual(1, code, said)
                self.assertEqual([], self._left())

    def test_a_client_without_an_answer_is_a_failure(self) -> None:
        code, said = self._run(self.given, said="")
        self.assertEqual(1, code, said)
        self.assertEqual([], self._left())

    def test_what_a_broken_run_left_is_removed_before(self) -> None:
        older = rendered(self.ROLE, is_stack_host=True)
        self.assertNotEqual(
            older["SIGN_IN_CLIENT_B64"], self.given["SIGN_IN_CLIENT_B64"]
        )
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
        given = rendered(self.ROLE, is_stack_host=False)
        code, said = self._run(given, held=["Namespace"], said="")
        self.assertEqual(0, code, said)
