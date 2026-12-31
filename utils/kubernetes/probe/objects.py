from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, Any

from ..cluster import (  # noqa: TID252  Ansible ships it without the package utils
    ENFORCE_LABEL,
    RESTRICTED,
)
from .pods import container

if TYPE_CHECKING:
    from collections.abc import Callable

PROBE_LABEL = "infinito.nexus/check"
KINDS = ("deployment", "job", "networkpolicy", "secret", "service")
POLL_SECONDS = 2


class Objects:
    """
    Args:
        run: calls kubectl, as for ``Account``.
        namespace: the namespace of the check.
        image: a public image with ``httpd`` and ``nc`` of BusyBox.
        program: what the test pods run, as the argument of the module.
        timeout: seconds one test may take.
    """

    def __init__(
        self,
        run: Callable[..., str],
        namespace: str,
        image: str,
        program: str,
        timeout: int,
    ) -> None:
        self.run = run
        self.namespace = namespace
        self.image = image
        self.program = program
        self.timeout = timeout

    def runs(self, function: str, *arguments: str) -> dict[str, Any]:
        """
        Args:
            function: the function of the program.
            arguments: what it is given.

        Returns:
            A container that runs it.
        """
        return container(
            self.image, "sh", "-c", self.program, "sh", function, *arguments
        )

    def named(
        self, kind: str, version: str, name: str, **fields: Any
    ) -> dict[str, Any]:
        return {
            "apiVersion": version,
            "kind": kind,
            "metadata": {
                "name": f"check-{name}",
                "namespace": self.namespace,
                "labels": {PROBE_LABEL: name},
            },
            **fields,
        }

    def job(self, name: str, spec: dict[str, Any]) -> dict[str, Any]:
        template = {"metadata": {"labels": {PROBE_LABEL: name}}, "spec": spec}
        fields = {
            "backoffLimit": 0,
            "activeDeadlineSeconds": self.timeout,
            "template": template,
        }
        return self.named("Job", "batch/v1", name, spec=fields)

    def apply(self, *items: dict[str, Any]) -> None:
        document = {"apiVersion": "v1", "kind": "List", "items": list(items)}
        self.run(
            ["apply", "--server-side", "--field-manager=infinito-check", "-f", "-"],
            json.dumps(document),
        )

    def clear(self) -> None:
        self.run(
            [
                "delete",
                ",".join(KINDS),
                "--namespace",
                self.namespace,
                "--selector",
                PROBE_LABEL,
                "--ignore-not-found",
                "--cascade=foreground",
                f"--timeout={self.timeout}s",
            ]
        )

    def enter(self) -> None:
        self.leave()
        labels = {PROBE_LABEL: self.namespace, ENFORCE_LABEL: RESTRICTED}
        item = {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {"name": self.namespace, "labels": labels},
        }
        self.run(["create", "-f", "-"], json.dumps(item))

    def leave(self) -> None:
        self.run(
            [
                "delete",
                "namespace",
                "--selector",
                f"{PROBE_LABEL}={self.namespace}",
                "--ignore-not-found",
                f"--timeout={self.timeout}s",
            ]
        )

    def pods(self, name: str) -> list[dict[str, Any]]:
        scope = ["--namespace", self.namespace, "--selector", f"{PROBE_LABEL}={name}"]
        return json.loads(self.run(["get", "pod", *scope, "-o", "json"]))["items"]

    def awaited(self, look: Callable[[], Any]) -> Any:
        """
        Args:
            look: returns what is waited for, or None as long as it is not there.

        Returns:
            What ``look`` found, None when the time is over.
        """
        started = time.monotonic()
        while True:
            found = look()
            if found is not None or time.monotonic() - started >= self.timeout:
                return found
            time.sleep(POLL_SECONDS)
