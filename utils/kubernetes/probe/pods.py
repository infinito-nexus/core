"""What the test pods of a check run, and what their answers mean.

Trip-wire: ``library/kubernetes_probe.py`` imports it as
``ansible.module_utils.kubernetes.probe.pods``, and Ansible ships it to the
target without the rest of the repository. It may import nothing from ``utils``.
"""

from __future__ import annotations

from typing import Any

OPEN_PORT, CLOSED_PORT, UNASKED_PORT = 8080, 8081, 8082
UNREACHED, NOT_CLOSED = 2, 3
NOBODY = 65534
ATTEMPTS = 30
ENVIRONMENT = [
    {"name": name, "value": str(value)}
    for name, value in {
        "ATTEMPTS": ATTEMPTS,
        "OPEN_PORT": OPEN_PORT,
        "CLOSED_PORT": CLOSED_PORT,
        "UNASKED_PORT": UNASKED_PORT,
        "UNREACHED": UNREACHED,
        "NOT_CLOSED": NOT_CLOSED,
    }.items()
]


def container(image: str, *command: str) -> dict[str, Any]:
    """
    Args:
        image: the image it starts.
        command: what it runs.

    Returns:
        A container with the rights of an app.
    """
    return {
        "image": image,
        "command": [*command],
        "env": ENVIRONMENT,
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "capabilities": {"drop": ["ALL"]},
        },
        "resources": {
            "requests": {"cpu": "10m", "memory": "16Mi"},
            "limits": {"cpu": "100m", "memory": "32Mi"},
        },
    }


def pod(**fields: Any) -> dict[str, Any]:
    """
    Args:
        fields: what the pod sets beside its rights, such as ``containers``.

    Returns:
        A pod with the rights of an app.
    """
    return {
        "automountServiceAccountToken": False,
        "enableServiceLinks": False,
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": NOBODY,
            "runAsGroup": NOBODY,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
        **fields,
    }


def ready_address(pods: list[dict[str, Any]]) -> str | None:
    """
    Args:
        pods: pods as the cluster lists them.

    Returns:
        The address of the first one that is ready, None while none is.
    """
    for item in pods:
        status = item.get("status") or {}
        for condition in status.get("conditions") or []:
            if condition["type"] == "Ready" and condition["status"] == "True":
                return status["podIP"]
    return None


def hindrance(pods: list[dict[str, Any]]) -> str:
    """
    Args:
        pods: pods as the cluster lists them.

    Returns:
        Why they do not run, as far as the cluster says so.
    """
    for item in pods:
        status = item.get("status") or {}
        for entry in (
            *(status.get("initContainerStatuses") or []),
            *(status.get("containerStatuses") or []),
        ):
            waiting = (entry.get("state") or {}).get("waiting") or {}
            if waiting.get("message"):
                return f"{waiting.get('reason')}: {waiting['message']}"
        for condition in status.get("conditions") or []:
            if condition["status"] == "False" and condition.get("message"):
                return condition["message"]
    return "the cluster names no reason"


def ending(pods: list[dict[str, Any]], field: str) -> dict[str, Any] | None:
    """
    Args:
        pods: pods as the cluster lists them.
        field: the list of container states to look at.

    Returns:
        How the first container in that list ended, None while all of them run.
    """
    for item in pods:
        for entry in (item.get("status") or {}).get(field) or []:
            terminated = (entry.get("state") or {}).get("terminated")
            if terminated:
                return terminated
    return None


def names_refusal(
    given: str, namespace: str, name: str, resolver: str, domain: str
) -> str:
    """
    Args:
        given: the lines ``nameserver`` and ``search`` the cluster gave a pod.
        namespace: the namespace of that pod.
        name: the name it did not find.
        resolver: the address the apps ask for names.
        domain: the domain the name of every Service ends in.

    Returns:
        Which variable does not fit the cluster, with the value the cluster uses.
    """
    entries = [line.split() for line in given.splitlines()]
    servers = [item for key, *items in entries if key == "nameserver" for item in items]
    prefix = f"{namespace}.svc."
    domains = [
        item.removeprefix(prefix).rstrip(".")
        for key, *items in entries
        if key == "search"
        for item in items
        if item.startswith(prefix)
    ]
    wrong = [
        f"{variable} is {value}, this cluster uses {' and '.join(used)}"
        for variable, value, used in (
            ("NETWORK_KUBERNETES_DNS_RESOLVER", resolver, servers),
            ("NETWORK_KUBERNETES_DOMAIN", domain, domains),
        )
        if used and value not in used
    ]
    return f"a pod does not find {name} at {resolver}: " + (
        "; ".join(wrong) or "the name service of this cluster does not answer there"
    )
