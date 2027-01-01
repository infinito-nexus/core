from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from utils.kubernetes.stack import PART_LABEL
from utils.kubernetes.status import (
    ENGINE_LABEL,
    HEALTHY,
    INSTANCE,
    INSTANCE_LABEL,
)
from utils.roles.db.faults.cluster import SHARED, Cluster
from utils.roles.db.kubernetes import WRITER_SUFFIX

if TYPE_CHECKING:
    from collections.abc import Mapping

DEFINITION = "clusters.postgresql.cnpg.io"


class PostgresCluster(Cluster):
    """The central PostgreSQL, which CloudNativePG runs."""

    LABEL = ENGINE_LABEL
    ROLE = SHARED
    UNIT = "bytes"

    def image(self, service: Mapping[str, Any]) -> str:
        cluster = service["cluster"]
        return f"{cluster['image']}:{cluster['tag']}"

    def state(self) -> dict[str, Any]:
        return self.own(DEFINITION, self.name)

    def is_instance(self, labels: Mapping[str, str]) -> bool:
        return super().is_instance(labels) and labels.get(INSTANCE_LABEL) == INSTANCE

    def direct(self, port: int) -> tuple[str, int]:
        return self.name + WRITER_SUFFIX, port

    def engine_gaps(self) -> list[str]:
        state = self.state()
        status, wanted = state["status"], state["spec"]["instances"]
        ready, phase = status.get("readyInstances", 0), status.get("phase")
        if phase == HEALTHY and ready == wanted:
            return []
        return [f"{ready} of {wanted} instances, {phase}"]

    def writer(self) -> tuple[str, str]:
        pod = self.state()["status"]["currentPrimary"]
        return pod, self.own("pod", pod)["spec"]["nodeName"]

    def replicas(self) -> dict[str, str]:
        state = self.state()["status"]
        return {
            pod: self.own("pod", pod)["spec"]["nodeName"]
            for pod in sorted(state["instanceNames"])
            if pod != state["currentPrimary"]
        }

    def database(self, application: str) -> str:
        chosen = f"--selector={PART_LABEL}={application}"
        listed = self.own("databases.postgresql.cnpg.io", chosen)["items"]
        return listed[0]["spec"]["name"]

    def ask_instance(
        self, instance: str, database: str, statement: str, **values: object
    ) -> str:
        return self.ask(
            [instance, f"--container={self.engine}"],
            statement,
            "psql",
            f"--dbname={database}",
            "--quiet",
            "--tuples-only",
            "--no-align",
            *(f"--set={name}={value}" for name, value in values.items()),
        )

    def hold_back(self, pod: str, script: str, seconds: int, database: str) -> None:
        place = [pod, f"--container={self.engine}"]
        given = (str(seconds), self.text("receiver.sql"))
        self.run_in(place, "sh", "-c", script, "sh", *given)

    def behind(self, pod: str) -> int:
        received = self.ask_instance(pod, "postgres", self.text("received.sql"))
        behind = self.text("bytes_behind.sql")
        return int(self.administrator("postgres", behind, received=received.strip()))

    def move_writer(self, pod: str) -> None:
        """
        Args:
            pod: the pod of the writer. A replica is asked to take over, as an
                administrator asks for it with the plugin of the operator.
        """
        status = self.state()["status"]
        healthy = status["instancesStatus"]["healthy"]
        chosen = next(name for name in sorted(healthy) if name != pod)
        asked = {
            "targetPrimary": chosen,
            "targetPrimaryTimestamp": datetime.now(tz=UTC).isoformat(),
            "phase": "Switchover in progress",
            "phaseReason": f"Switching over to {chosen}",
        }
        self.call(
            "patch",
            DEFINITION,
            self.name,
            f"--namespace={self.namespace}",
            "--subresource=status",
            "--type=merge",
            f"--patch={json.dumps({'status': asked})}",
        )
