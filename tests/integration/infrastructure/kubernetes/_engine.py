"""What the role of a central engine asks for in a cluster, without a cluster."""

from __future__ import annotations

from typing import Any

from ansible.template import trust_as_template

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.modes import KUBERNETES

from ._render import _templar


def value(role: str, text: str, **variables: Any) -> Any:
    """
    Args:
        role: the role id of the engine.
        text: a template that may use the variables of the role.
        variables: what stands for facts of the play.

    Returns:
        What the template gives on kubernetes.
    """
    templar = _templar(role, 0, KUBERNETES)
    given = templar.available_variables
    addresses = {"all_ipv4_addresses": ["192.0.2.10"], "all_ipv6_addresses": []}
    facts = {**given["ansible_facts"], **addresses}
    templar.available_variables = {
        **given,
        "IS_KUBERNETES_MODE": True,
        "hostvars": {
            host: {**values, "ansible_facts": facts}
            for host, values in given["hostvars"].items()
        },
        **variables,
    }
    return templar.template(trust_as_template(text))


def rendered(
    role: str, text: str, **variables: Any
) -> dict[tuple[str, str], dict[str, Any]]:
    """
    Args:
        role: the role id of the engine.
        text: a template that gives ``base`` and ``waves``.
        variables: what stands for facts of the play.

    Returns:
        The objects by kind and name.
    """
    found = value(role, text, **variables)
    items = [*found["base"], *(item for wave in found["waves"] for item in wave)]
    return {(item["kind"], item["metadata"]["name"]): item for item in items}


def tasks(role: str, name: str) -> list[dict[str, Any]]:
    """
    Args:
        role: the role id of the engine.
        name: a file below its tasks.

    Returns:
        The tasks as they are written.
    """
    return load_yaml_any(str(PROJECT_ROOT / "roles" / role / "tasks" / name))


def server(name: str, version: str) -> dict[str, Any]:
    """
    Args:
        name: the name of a server that answers.
        version: the release of Kubernetes it runs.

    Returns:
        The server as the cluster lists it.
    """
    return {
        "kind": "Node",
        "metadata": {"name": name},
        "spec": {},
        "status": {
            "conditions": [{"type": "Ready", "status": "True"}],
            "nodeInfo": {"kubeletVersion": f"v{version}.0"},
        },
    }
