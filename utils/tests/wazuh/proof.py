from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING, Any

from utils.roles.applications.wazuh.content import FOLDER
from utils.roles.applications.wazuh.monitoring import NONE
from utils.roles.meta_lookup import get_role_lifecycle
from utils.tests.wazuh import (
    NOT_PROVEN,
    PROBE_ATTACK,
    PROBE_REQUEST,
    PROBE_SHELL,
    PROBES,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping
    from pathlib import Path

    from utils.roles.applications.wazuh.monitoring import RoleMonitoring

EMPTY = {"probes": {}, "live": {}, "tried": {}}
OLDEST = dt.timedelta(days=60)
AGAIN = dt.timedelta(days=14)
MIDNIGHT = dt.timedelta(days=1)
NEVER = "0001-01-01"
HEAD = (
    "| Role | Stage | Target tier | Proven tier | Not proven | Seen live | Job |",
    "|---|---|---|---|---|---|---|",
)


def merged(ledger: Mapping[str, Any], run: Mapping[str, Any]) -> dict[str, Any]:
    """
    Args:
        ledger: what earlier runs proved: per application the ``date`` and the
            ``job`` of each of its ``probes``, the same with a ``finding`` for
            the last ``live`` one, and the day it was last ``tried``.
        run: the same of this run.

    Returns:
        Both, where this run says something new.
    """
    held = {**EMPTY, **ledger}
    probes = {app: dict(said) for app, said in held["probes"].items()}
    for app, said in run["probes"].items():
        probes[app] = {**probes.get(app, {}), **said}
    return {
        "probes": probes,
        "live": {**held["live"], **run["live"]},
        "tried": {**held["tried"], **run["tried"]},
    }


def unproven(role: RoleMonitoring, proofs: Collection[str]) -> list[str]:
    """
    Args:
        role: a role.
        proofs: the probes that were proven for it.

    Returns:
        The probes it still needs, its log line first.
    """
    wanted = (PROBE_REQUEST, *role.probes)
    return [probe for probe in PROBES if probe in wanted and probe not in proofs]


def proven_tier(role: RoleMonitoring, proofs: Collection[str], roles_dir: Path) -> str:
    """
    Args:
        role: a role.
        proofs: the probes that were proven for it.
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        The tier they prove. Tier 2 needs rules of its own, whose samples the
        job that reads the proofs loads and reads first.
    """
    if role.contract and role.contract.tier == NONE:
        return NONE
    if PROBE_REQUEST not in proofs:
        return NOT_PROVEN
    if not role.probes or unproven(role, proofs):
        return "0"
    own = (roles_dir / role.role / FOLDER / "rules").is_dir()
    return "2" if own else "1"


def table(
    roles: Iterable[RoleMonitoring],
    ledger: Mapping[str, Any],
    deployed: Collection[str],
    roles_dir: Path,
) -> str:
    """
    Args:
        roles: every role with its contract.
        ledger: what :func:`merged` returns.
        deployed: the stages CI deploys.
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        A Markdown table of the proven tiers.
    """
    lines = [*HEAD]
    for role in roles:
        stage = get_role_lifecycle(roles_dir / role.role) or ""
        proofs = ledger["probes"].get(role.role, {}) if stage in deployed else {}
        target = role.contract.tier if role.contract else ""
        tier = proven_tier(role, proofs, roles_dir)
        missing = "" if tier == NONE else ", ".join(unproven(role, proofs))
        live = ledger["live"].get(role.role)
        newest = max(proofs.values(), key=lambda one: one["date"], default=None)
        job = newest and newest["job"]
        cells = (
            f"`{role.role}`",
            stage,
            str(target),
            tier,
            missing,
            f"{live['date']}: {live['finding']}" if live else "",
            f"[{newest['date']}]({job})" if job else "",
        )
        lines.append(f"| {' | '.join(cells)} |")
    return "\n".join(lines) + "\n"


def last_seen(ledger: Mapping[str, Any], application: str) -> dt.date:
    live = ledger.get("live", {}).get(application, {})
    return dt.date.fromisoformat(live.get("date", NEVER))


def overdue(ledger: Mapping[str, Any], today: dt.date) -> dict[str, dt.date]:
    """
    Args:
        ledger: what :func:`merged` returns.
        today: the day of the run.

    Returns:
        The applications a deployed Wazuh found something of too long ago,
        with the day it did.
    """
    seen = {app: last_seen(ledger, app) for app in sorted(ledger["live"])}
    return {app: last for app, last in seen.items() if today - last > OLDEST}


def next_apps(
    candidates: Iterable[str],
    roles: Iterable[RoleMonitoring],
    ledger: Mapping[str, Any],
    count: int,
    today: dt.date,
) -> list[str]:
    """
    Args:
        candidates: the applications a deploy beside Wazuh is possible for.
        roles: every role with its contract.
        ledger: what earlier runs proved.
        count: how many take a turn.
        today: the day of the run.

    Returns:
        Those whose last try is the longest ago and of which Wazuh can find
        something. One whose try failed two weeks ago goes before them, but
        only one a night, so broken applications do not keep the others from
        their turn.
    """
    seen = {
        role.role for role in roles if {PROBE_ATTACK, PROBE_SHELL} & set(role.probes)
    }
    tried = {**EMPTY, **ledger}["tried"]
    waiting = sorted(set(candidates) & seen, key=lambda app: (tried.get(app, ""), app))
    failed = [
        app
        for app in waiting
        if app in tried
        and (day := dt.date.fromisoformat(tried[app])) - last_seen(ledger, app)
        > MIDNIGHT
        and today - day >= AGAIN
    ]
    turn = dict.fromkeys([*failed[:1], *waiting])
    return list(turn)[:count]
