"""Filters for what an inventory lacks before a deploy to a customer's cluster.

Usage:

    {{ ['svc-ai-tika'] | kubernetes_inventory_gaps(
         lookup('applications'), KUBERNETES_REGISTRY,
         {'NETWORK_KUBERNETES_POD_CIDR': NETWORK_KUBERNETES_POD_CIDR}) }}
    {{ NETWORK_KUBERNETES_CLOSED_CIDRS | kubernetes_ranges_left_out(
         {'the range of the pods': NETWORK_KUBERNETES_POD_CIDR}) }}
    {{ ['web-app-openclaw'] | kubernetes_runtimes(
         lookup('applications'), SANDBOX_RUNTIME) }}
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from jinja2 import Environment, nodes, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.kubernetes.errors import RenderError
from utils.kubernetes.ranges import left_out
from utils.kubernetes.rights import declared_rights, where
from utils.kubernetes.roles import sandboxed_roles
from utils.roles.applications.config import get
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

_BUILD = re.compile(r"^\s*build:|\bbuild\.yml\.j2$", re.MULTILINE)
_ENVIRONMENT = Environment(
    autoescape=select_autoescape(),
    extensions=["jinja2.ext.do", "jinja2.ext.loopcontrols"],
)


def _outside_conditions(node: nodes.Node) -> str:
    """
    Args:
        node: a parsed template, or a part of it.

    Returns:
        Its text and the strings it hands to a lookup, without the branches of
        any ``if``.
    """
    if isinstance(node, (nodes.If, nodes.CondExpr)):
        return ""
    if isinstance(node, nodes.TemplateData):
        return node.data
    if isinstance(node, nodes.Const) and isinstance(node.value, str):
        return f"{node.value}\n"
    return "".join(map(_outside_conditions, node.iter_child_nodes()))


def builds_image(role: str, services: Mapping[str, Any]) -> bool:
    """
    Args:
        role: a role with a compose template.
        services: the services of its configuration.

    Returns:
        Whether the role builds an image in every deploy with this
        configuration. A ``build:`` below a condition of the template counts
        only when a service that is on is declared ``custom``.
    """
    if any(
        service.get("custom") and service.get("enabled", True)
        for service in services.values()
        if isinstance(service, Mapping)
    ):
        return True
    template = read_text(str(PROJECT_ROOT / "roles" / role / ROLE_FILE_TEMPL_COMPOSE))
    return bool(_BUILD.search(_outside_conditions(_ENVIRONMENT.parse(template))))


def kubernetes_inventory_gaps(
    roles: Iterable[str],
    applications: Mapping[str, Any],
    registry: str,
    values: Mapping[str, Any],
) -> list[str]:
    """
    Args:
        roles: the roles the inventory deploys to the cluster.
        applications: the configuration of every role.
        registry: the value of ``KUBERNETES_REGISTRY``.
        values: what every deploy needs, by the name of its variable.

    Returns:
        A line per value that is empty, per service that needs root or an account
        of its own, and per role that builds its image while there is no
        registry.
    """
    lines = [
        f"{name} is not set in the inventory"
        for name, value in values.items()
        if not value
    ]
    for role in roles:
        services = get(applications, role, "services", strict=False) or {}
        try:
            rights = declared_rights(role, services)
        except RenderError as exc:
            lines.append(str(exc))
            continue
        lines.extend(
            f"{role}: service {name!r} runs as root by the exception in "
            f"{where(role)}, and its policy would count for the whole cluster; "
            "take the app out of the inventory"
            for name, held in rights.items()
            if held.reason is not None
        )
        lines.extend(
            f"{role}: service {name!r} calls the API of the cluster as "
            f"{held.account!r}, see {where(role)}, and the deploy account may "
            "create no account; take the app out of the inventory"
            for name, held in rights.items()
            if held.account is not None
        )
        if not registry and builds_image(role, services):
            lines.append(
                f"{role} builds its own image, and KUBERNETES_REGISTRY names no "
                "registry the deploying host pushes to and the servers pull from"
            )
    return lines


def kubernetes_runtimes(
    roles: Iterable[str], applications: Mapping[str, Any], sandbox: str
) -> dict[str, list[str]]:
    """
    Args:
        roles: the roles the inventory deploys to the cluster.
        applications: the configuration of every role.
        sandbox: the value of ``SANDBOX_RUNTIME``.

    Returns:
        The roles whose pods start in the sandbox runtime, by its name. Empty
        when none does.
    """
    sandboxed = sandboxed_roles(roles, applications)
    return {sandbox: sandboxed} if sandboxed else {}


def kubernetes_ranges_left_out(
    closed: Iterable[str], ranges: Mapping[str, str]
) -> list[str]:
    """
    Args:
        closed: the value of ``NETWORK_KUBERNETES_CLOSED_CIDRS``.
        ranges: a range of the cluster by what it stands for. An empty one is a
            line of ``kubernetes_inventory_gaps`` already, and so is an empty
            ``closed``.

    Returns:
        A line per range that ``closed`` does not hold.
    """
    given = {what: address for what, address in ranges.items() if address}
    return left_out(closed, given) if closed else []


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "kubernetes_inventory_gaps": kubernetes_inventory_gaps,
            "kubernetes_ranges_left_out": kubernetes_ranges_left_out,
            "kubernetes_runtimes": kubernetes_runtimes,
        }
