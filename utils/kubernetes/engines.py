"""How the cluster marks each engine that several apps share."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from utils.kubernetes.model import ROLE_LABEL, SERVICE_LABEL
from utils.kubernetes.status import (
    ENGINE_LABEL,
    INSTANCE,
    INSTANCE_LABEL,
    WRITER_MARK,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


@dataclass(frozen=True)
class Engine:
    """
    Attributes:
        label: the label of its claims and its pods that names its cluster.
        marks: the labels they have beside it. Without them the same label may
            stand on objects of another role.
        writer: the other labels of the one pod that takes writes, empty for an
            engine of which an instance is ready only while it reaches a writer.
        container: the container it runs in.
        maintenance: the database every cluster has from its first start, empty
            for an engine that holds one directory for all apps.
        has_extensions: whether an administrator adds a part of a database that
            its dump does not hold.
    """

    label: str
    writer: Mapping[str, str]
    container: str
    marks: Mapping[str, str] = field(default_factory=dict)
    maintenance: str = ""
    has_extensions: bool = False

    def cluster_of(self, labels: Mapping[str, str]) -> str:
        """
        Args:
            labels: the labels of a claim or a pod.

        Returns:
            The name of the cluster of this engine it belongs to, empty when it
            belongs to none.
        """
        if self.marks.items() <= labels.items():
            return labels.get(self.label, "")
        return ""


ENGINES = {
    "mariadb": Engine(
        label=SERVICE_LABEL,
        marks={ROLE_LABEL: "svc-db-mariadb"},
        writer=WRITER_MARK,
        container="mariadb",
        maintenance="mysql",
    ),
    "openldap": Engine(
        label=SERVICE_LABEL,
        marks={ROLE_LABEL: "svc-db-openldap"},
        writer=WRITER_MARK,
        container="openldap",
    ),
    "postgres": Engine(
        label=ENGINE_LABEL,
        writer={INSTANCE_LABEL: INSTANCE, "cnpg.io/instanceRole": "primary"},
        container="postgres",
        maintenance="postgres",
        has_extensions=True,
    ),
}
"""Those whose data the backup keeps."""

REPLICATED = {
    **ENGINES,
    "redis": Engine(
        label=SERVICE_LABEL,
        marks={ROLE_LABEL: "svc-db-redis"},
        writer={},
        container="redis",
    ),
}
"""Those whose instances copy their data to a new one."""
