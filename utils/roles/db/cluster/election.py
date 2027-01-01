"""What the instances need whose writer ``infinito_elector`` picks by a Lease."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.kubernetes.model import SERVICE_LABEL
from utils.kubernetes.status import WRITER_MARK
from utils.roles.db.cluster.instances import instance_names
from utils.roles.db.cluster.objects import named

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

ACCOUNT_FOLDER = "/var/run/secrets/kubernetes.io/serviceaccount"
RBAC = "rbac.authorization.k8s.io"
LEASES = "coordination.k8s.io"
PULSE_FILE = "/dev/shm/infinito-elector-pulse"  # noqa: S108 - memory of the pod, the root is read-only


def variables(
    told: Mapping[str, str], plain: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """
    Args:
        told: fields of the pod by the names of their variables.
        plain: the other variables. They may use those of ``told``.

    Returns:
        The environment of a container.
    """
    return [
        *(
            {"name": key, "valueFrom": {"fieldRef": {"fieldPath": path}}}
            for key, path in told.items()
        ),
        *({"name": key, "value": str(value)} for key, value in plain.items()),
    ]


def election(role: str, name: str, engine: str, port: int) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        name: the name of the cluster, which its Lease has, too.
        engine: the engine as the program knows it.
        port: the one on which the program says whether its instance is the writer.

    Returns:
        The settings of the program that every engine has.
    """
    return {
        "ELECTOR_ENGINE": engine,
        "ELECTOR_LOCK": "kubernetes",
        "ELECTOR_API_SERVER": "https://$(KUBERNETES_SERVICE_HOST):$(KUBERNETES_SERVICE_PORT_HTTPS)",
        "ELECTOR_API_TOKEN_FILE": f"{ACCOUNT_FOLDER}/token",
        "ELECTOR_API_CA_FILE": f"{ACCOUNT_FOLDER}/ca.crt",
        "ELECTOR_NAMESPACE": role,
        "ELECTOR_LEASE": name,
        "ELECTOR_POD_SELECTOR": f"{SERVICE_LABEL}={name}",
        "ELECTOR_PORT": port,
        "ELECTOR_PULSE_FILE": PULSE_FILE,
    }


def goes_round() -> dict[str, Any]:
    """
    Returns:
        The question whether the election program stands still beside an engine
        that goes on. Such a program cannot end its engine any more, so both get
        little time to leave.
    """
    return {
        "exec": {"command": ["python3", "-m", "infinito_elector.pulse"]},
        "periodSeconds": 10,
        "timeoutSeconds": 10,
        "failureThreshold": 3,
        "terminationGracePeriodSeconds": 5,
    }


def rights(
    role: str, name: str, instances: int, notes: Sequence[str] = ()
) -> list[dict[str, Any]]:
    """
    Args:
        role: the role id, which is also the namespace.
        name: the name of the cluster, which its Lease has, too.
        instances: how many instances it has.
        notes: the Leases the instances leave each other a word in.

    Returns:
        The account of the instances. It reaches the Lease that says who the
        writer is and the notes, and changes the instances only, because it
        labels the writer.
    """
    rules = [
        {
            "apiGroups": [LEASES],
            "resources": ["leases"],
            "verbs": ["create", "list"] if notes else ["create"],
        },
        {
            "apiGroups": [LEASES],
            "resources": ["leases"],
            "resourceNames": [name, *notes],
            "verbs": ["get", "update"],
        },
        {"apiGroups": [""], "resources": ["pods"], "verbs": ["list"]},
        {
            "apiGroups": [""],
            "resources": ["pods"],
            "resourceNames": instance_names(name, instances),
            "verbs": ["patch"],
        },
    ]
    return [
        named(role, "v1", "ServiceAccount", name, automountServiceAccountToken=False),
        named(role, f"{RBAC}/v1", "Role", name, rules=rules),
        named(
            role,
            f"{RBAC}/v1",
            "RoleBinding",
            name,
            roleRef={"apiGroup": RBAC, "kind": "Role", "name": name},
            subjects=[{"kind": "ServiceAccount", "name": name, "namespace": role}],
        ),
    ]


def writer(
    role: str, name: str, service: str, engine: str, port: int
) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        name: the name of the cluster.
        service: the name of the Service.
        engine: the name of the port.
        port: the one on which an instance takes writes.

    Returns:
        The Service the deploy finds the pod of the writer by. No app may use it.
    """
    return named(
        role,
        "v1",
        "Service",
        service,
        spec={
            "selector": {SERVICE_LABEL: name, **WRITER_MARK},
            "ports": [{"name": engine, "port": port, "targetPort": port}],
        },
    )
