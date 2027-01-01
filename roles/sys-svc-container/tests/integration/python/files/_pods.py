"""A role in a cluster for the tests of the wrapper: a kubectl that runs the command here."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.cache.files import read_text

from ._installed import install

if TYPE_CHECKING:
    from collections.abc import Sequence

KUBECTL = read_text(str(Path(__file__).parent / "fixtures" / "kubectl.sh"))


def deployment(**status: int) -> dict:
    ready = {
        "observedGeneration": 2,
        "replicas": 1,
        "updatedReplicas": 1,
        "availableReplicas": 1,
    }
    return {
        "kind": "Deployment",
        "metadata": {"generation": 2, "name": "app", "namespace": "web-app-x"},
        "spec": {"replicas": 1, "selector": {"matchLabels": {"service": "app"}}},
        "status": ready | status,
    }


def daemon_set(**status: int) -> dict:
    ready = {
        "observedGeneration": 1,
        "desiredNumberScheduled": 2,
        "updatedNumberScheduled": 2,
        "numberAvailable": 2,
    }
    return {
        "kind": "DaemonSet",
        "metadata": {"generation": 1, "name": "app", "namespace": "web-app-x"},
        "spec": {"selector": {"matchLabels": {"role": "web-app-x", "service": "app"}}},
        "status": ready | status,
    }


def job(
    name: str,
    created: str,
    conditions: Sequence[str] = (),
    met: str = "True",
    **status: int,
) -> dict:
    return {
        "kind": "Job",
        "metadata": {
            "name": name,
            "namespace": "web-app-x",
            "creationTimestamp": created,
        },
        "status": status
        | {"conditions": [{"type": item, "status": met} for item in conditions]},
    }


def pod(name: str, state: str = "running", **metadata: str) -> dict:
    return {
        "metadata": {"name": name, **metadata},
        "status": {"containerStatuses": [{"state": {state: {}}}]},
    }


def service(name: str, namespace: str, **selector: str) -> dict:
    return {
        "kind": "Service",
        "metadata": {"name": name, "namespace": namespace},
        "spec": {"selector": selector} if selector else {},
    }


class Pods(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        self.log = self.folder / "kubectl.log"
        self.answer = self.folder / "answer.json"
        self.pods = self.folder / "pods.json"
        self.jobs = self.folder / "jobs.json"
        self.jobs.write_text("")
        self.services = self.folder / "services.json"
        self.services.write_text("")
        self.answer.write_text(json.dumps(deployment()))
        self.run_on(pod("app-a"))
        install(self.folder)
        self.program("kubectl", KUBECTL)

    def run_on(self, *pods: dict) -> None:
        self.pods.write_text(json.dumps({"kind": "List", "items": pods}))

    def program(self, name: str, text: str) -> None:
        (self.folder / name).write_text(text)
        (self.folder / name).chmod(0o755)

    def container(
        self, *arguments: str, **given: Any
    ) -> subprocess.CompletedProcess[bytes]:
        return self.launch("container", *arguments, **given)

    def launch(
        self,
        name: str,
        *arguments: str,
        data: bytes = b"",
        stdin: int | None = None,
        through: Sequence[str] = (),
        **variables: str,
    ) -> subprocess.CompletedProcess[bytes]:
        given = {"input": data} if stdin is None else {"stdin": stdin}
        return subprocess.run(
            [*through, str(self.folder / name), *arguments],
            **given,
            capture_output=True,
            check=False,
            timeout=30,
            env={
                "PATH": f"{self.folder}:{os.environ['PATH']}",
                "KUBECTL_LOG": str(self.log),
                "KUBECTL_ANSWER": str(self.answer),
                "KUBECTL_PODS": str(self.pods),
                "KUBECTL_JOBS": str(self.jobs),
                "KUBECTL_SERVICES": str(self.services),
                **variables,
            },
        )

    def called(self) -> list[str]:
        text = self.log.read_text()  # nocheck: cache-read  the test writes it anew
        return [line for line in text.splitlines() if not line.startswith("get ")]

    def asked(self) -> list[str]:
        text = self.log.read_text()  # nocheck: cache-read  the test writes it anew
        return [line for line in text.splitlines() if line.startswith("get ")]
