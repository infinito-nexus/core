# covers: utils/kubernetes/**
from __future__ import annotations

import json
import unittest
from typing import TYPE_CHECKING, Any

from utils.kubernetes.backup import central, directory
from utils.kubernetes.backup.errors import BackupError
from utils.kubernetes.backup.settings import Place
from utils.kubernetes.model import ROLE_LABEL, SERVICE_LABEL

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

ROLE = "svc-db-openldap"
NAME = "openldap"
OLD = "a" * 16


def _claim(role: str) -> dict[str, Any]:
    marks = {ROLE_LABEL: role, SERVICE_LABEL: NAME}
    return {"metadata": {"name": "data-openldap-0", "labels": marks}}


class _Cluster:
    """Three instances. The one change of the StatefulSet opens the new directory.

    Attributes:
        calls: the programs and the changes, in their order.
        silent: the instances that do not answer.
        refuses: whether the last instance refuses the entries.
        forgets: whether it starts again and forgets them.
        deployed: whether a deploy names the old directory again.
    """

    answer_seconds = copy_seconds = 1

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.silent: set[str] = set()
        self.refuses = False
        self.held = OLD
        self.replaced_by = ""
        self.forgets = False
        self.deployed = False
        self.named = OLD

    def listed(self, role: str, kind: str, _labels: Any = None) -> list[dict[str, Any]]:
        self.assert_known(role, kind)
        env = [
            {"name": "OTHER", "value": "1"},
            {"name": "GENERATION", "value": self.named},
        ]
        container = {"name": NAME, "env": env}
        return [
            {
                "metadata": {"name": NAME, "generation": 2},
                "spec": {
                    "replicas": 3,
                    "template": {"spec": {"containers": [container]}},
                },
                "status": {
                    "observedGeneration": 2,
                    "updatedReplicas": 3,
                    "readyReplicas": 3,
                },
            }
        ]

    def assert_known(self, role: str, kind: str) -> None:
        assert (role, kind) == (ROLE, "statefulsets")

    def pull(self, pod: Any, name: str, sink: Callable[[bytes], Any], **_: Any) -> None:
        self.calls.append(f"{name} {pod.name}")
        if pod.name in self.silent:
            raise BackupError("no route")
        if pod.name.endswith("-2") and self.held != OLD and not self.forgets:
            sink(f"{self.held}\n".encode())
        sink(b"end\n")

    def push(self, pod: Any, name: str, *given: str, source: Iterable[bytes]) -> None:
        self.calls.append(f"{name} {pod.name}")
        self.held = given[1]
        self.given = b"".join(source)
        if self.refuses:
            raise BackupError("the entries did not arrive complete")
        if self.replaced_by:
            self.silent.add(self.replaced_by)

    def run(self, words: list[str]) -> str:
        self.calls.append(words[0])
        (patch,) = [word for word in words if word.startswith("--patch=")]
        self.change = json.loads(patch.removeprefix("--patch="))
        if not self.deployed:
            self.named = self.change[1]["value"]["value"]
        return ""

    def wait(self, _seconds: int, look: Callable[[], Any], failure: Any) -> Any:
        found = look()
        if not found:
            raise BackupError(failure())
        return found


class TestRestoreOfADirectory(unittest.TestCase):
    def setUp(self) -> None:
        self.cluster = _Cluster()

    def _restore(self) -> None:
        directory.restore(self.cluster, ROLE, NAME, "sum", iter([b"dn: ", b"x"]))

    def test_the_cluster_names_the_new_directory_last_and_only_over_the_old(
        self,
    ) -> None:
        self._restore()
        self.assertEqual("replay/central/openldap.sh openldap-2", self.cluster.calls[0])
        self.assertEqual("patch", self.cluster.calls[-1])
        self.assertEqual(b"dn: x", self.cluster.given)
        test, replace = self.cluster.change
        path = "/spec/template/spec/containers/0/env/1"
        self.assertEqual(("test", path), (test["op"], test["path"]))
        self.assertEqual({"name": "GENERATION", "value": OLD}, test["value"])
        self.assertEqual(("replace", path), (replace["op"], replace["path"]))
        self.assertEqual(self.cluster.held, replace["value"]["value"])
        self.assertRegex(self.cluster.held, "^[0-9a-f]{16}$")

    def test_a_load_that_fails_leaves_the_old_directory(self) -> None:
        self.cluster.refuses = True
        with self.assertRaisesRegex(BackupError, "did not arrive complete"):
            self._restore()
        self.assertNotIn("patch", self.cluster.calls)

    def test_an_instance_that_is_gone_meanwhile_leaves_the_old_directory(self) -> None:
        self.cluster.replaced_by = "openldap-1"
        with self.assertRaisesRegex(BackupError, "no answer of openldap-1"):
            self._restore()
        self.assertNotIn("patch", self.cluster.calls)

    def test_a_last_instance_that_forgot_the_entries_leaves_the_old_directory(
        self,
    ) -> None:
        self.cluster.forgets = True
        with self.assertRaisesRegex(BackupError, "does not hold the restored"):
            self._restore()
        self.assertNotIn("patch", self.cluster.calls)

    def test_a_deploy_that_brings_the_old_directory_back_is_no_success(self) -> None:
        self.cluster.deployed = True
        with self.assertRaisesRegex(BackupError, "got another directory"):
            self._restore()

    def test_a_restore_waits_for_every_instance_but_for_no_directory(self) -> None:
        given = (self.cluster, Place(ROLE, directory.ENGINE, NAME), 1)
        self.assertEqual(["directory"], central.places_of(*given))
        self.cluster.silent = {"openldap-0"}
        with self.assertRaisesRegex(BackupError, "no answer of openldap-0"):
            central.places_of(*given)


class TestVolumesOfInstances(unittest.TestCase):
    def test_only_the_role_of_the_engine_has_volumes_of_its_instances(self) -> None:
        own, app = _claim(ROLE), _claim("web-app-lam")
        self.assertEqual(
            Place(ROLE, directory.ENGINE, NAME), central.operated_by(ROLE, own)
        )
        self.assertIsNone(central.operated_by("web-app-lam", app))


if __name__ == "__main__":
    unittest.main()
