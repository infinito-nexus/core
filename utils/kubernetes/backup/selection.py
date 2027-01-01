from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.kubernetes.backup.generation import written
from utils.kubernetes.backup.workloads import mounting, name_of

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from utils.kubernetes.backup.settings import App

BY_META = "its role declares backup: false in meta/volumes.yml"
BY_SERVICE = "only services that declare backup.disabled mount it"


def missing(generation: Path, role: str) -> dict[str, str]:
    """
    Args:
        generation: the folder of a generation.
        role: the role id.

    Returns:
        Why it lacks a claim of the role, for each it names. None when its
        manifest cannot be read any more.
    """
    start_of = f"{role}/"
    document = written(generation)
    return {
        what.removeprefix(start_of): why
        for part in ("failed", "left_out")
        for what, why in document.get(part, {}).items()
        if what.startswith(start_of)
    }


def left_out(
    app: App, claim: str, workloads: list[dict[str, Any]], service: str = ""
) -> str:
    """
    Args:
        app: the role.
        claim: one of its claims.
        workloads: its Deployments.
        service: the service that made the claim for each of its instances.

    Returns:
        Why the claim is not saved, empty when it is.
    """
    if claim in app.left_out:
        return BY_META
    services = {name_of(workload) for workload, _ in mounting(workloads, claim)}
    services |= {service} - {""}
    return BY_SERVICE if services and services <= app.unsaved else ""


def to_stop(
    app: App, claims: Iterable[str], workloads: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """
    Args:
        app: the role.
        claims: the claims that are copied as files.
        workloads: its Deployments.

    Returns:
        The Deployments that stand still meanwhile. The whole app stops as soon
        as one volume needs it, except a database, which answers for its dump.
    """
    stays = app.running | {database.service for database in app.databases}
    writers = {
        name_of(workload)
        for claim in claims
        for workload, _ in mounting(workloads, claim)
    }
    if writers <= stays:
        return []
    return [workload for workload in workloads if name_of(workload) not in stays]
