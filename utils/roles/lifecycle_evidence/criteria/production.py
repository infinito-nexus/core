from __future__ import annotations

from typing import TYPE_CHECKING

from utils.domains.canonical import canonical_domain
from utils.roles.lifecycle_evidence.model import FAILED, MET, Criterion

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from utils.roles.lifecycle_evidence.model import Probe


def production_url(roles_dir: Path, role: str, domain: str) -> str | None:
    """Args:
        roles_dir: the directory holding every role.
        role: the role id.
        domain: the production instance's ``DOMAIN_PRIMARY``.

    Returns:
        ``https://`` plus the role's first canonical domain on *domain*,
        ``None`` when the role declares none that renders from
        ``DOMAIN_PRIMARY`` alone.
    """
    host = canonical_domain(roles_dir, role, domain)
    return f"https://{host}/" if host else None


def traffic_criterion(
    roles_dir: Path, role: str, domain: str, probe: Callable[[str], Probe]
) -> Criterion:
    """Args:
        roles_dir: the directory holding every role.
        role: the role id.
        domain: the production instance's ``DOMAIN_PRIMARY``.
        probe: asks the URL at the time of the run.

    Returns:
        The ``production-traffic`` criterion: met when the role's production
        URL answers successfully now.
    """
    url = production_url(roles_dir, role, domain)
    if url is None:
        return Criterion(
            "production-traffic",
            FAILED,
            f"no canonical domain of {role} renders on {domain}",
            (),
        )
    answer = probe(url)
    status = MET if answer.ok else FAILED
    return Criterion("production-traffic", status, answer.detail, (url,))
