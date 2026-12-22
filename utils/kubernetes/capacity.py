"""Whether the memory a deploy requests still fits after the cluster loses a node."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from utils.kubernetes.errors import CapacityError

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

_QUANTITY = re.compile(r"(\d+)(Ki|Mi|Gi|Ti|Pi|Ei|k|M|G|T|P|E)?")
_FACTOR = {
    None: 1,
    "k": 10**3,
    "M": 10**6,
    "G": 10**9,
    "T": 10**12,
    "P": 10**15,
    "E": 10**18,
    "Ki": 2**10,
    "Mi": 2**20,
    "Gi": 2**30,
    "Ti": 2**40,
    "Pi": 2**50,
    "Ei": 2**60,
}
_LONG_RUNNING = frozenset({"Deployment", "StatefulSet"})


def memory(quantity: Any) -> int:
    """
    Args:
        quantity: a Kubernetes memory quantity, such as ``16Gi`` or ``16303384Ki``.

    Returns:
        The quantity in bytes.
    """
    match = _QUANTITY.fullmatch(str(quantity).strip())
    if not match:
        raise CapacityError(f"{quantity!r} is no memory quantity")
    return int(match.group(1)) * _FACTOR[match.group(2)]


def _pod(template: Mapping[str, Any]) -> int:
    return sum(
        memory(item["resources"]["requests"]["memory"])
        for item in template["spec"]["containers"]
    )


def requested(manifests: Iterable[Mapping[str, Any]]) -> int:
    """
    Args:
        manifests: every manifest a deploy applies.

    Returns:
        The memory requested by all replicas of the long-running workloads, plus
        the largest Job pod, in bytes. Jobs run one after the other, so only the
        largest needs room beside the rest.
    """
    steady, one_shot = 0, 0
    for item in manifests:
        if item["kind"] in _LONG_RUNNING:
            steady += int(item["spec"]["replicas"]) * _pod(item["spec"]["template"])
        elif item["kind"] == "Job":
            one_shot = max(one_shot, _pod(item["spec"]["template"]))
    return steady + one_shot


def check(
    manifests: Iterable[Mapping[str, Any]],
    allocatable: Iterable[Any],
    requested_elsewhere: int,
) -> None:
    """
    Args:
        manifests: every manifest the deploy applies.
        allocatable: the allocatable memory of every node, as Kubernetes
            quantities.
        requested_elsewhere: the memory, in bytes, requested by pods outside the
            namespaces this deploy applies.

    Raises:
        CapacityError: the requests would not fit on the nodes left after the
            largest one is lost. A single node has nothing to fail over to, so
            it is measured alone.
    """
    nodes = [memory(item) for item in allocatable]
    if not nodes:
        raise CapacityError("the cluster reports no node")
    available = sum(nodes) - (max(nodes) if len(nodes) > 1 else 0)
    needed = requested(manifests) + requested_elsewhere
    if needed > available:
        raise CapacityError(
            f"the deploy needs {needed // 2**20} MiB of requested memory, but the "
            f"cluster has {available // 2**20} MiB after losing its largest node; "
            "add a node or deploy fewer roles at once"
        )
