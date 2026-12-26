from __future__ import annotations

import json
import os

from utils.cache.base import _deep_merge
from utils.preflight.families import FLAVORS

_FAMILIES = {name: list(key) for key, name in FLAVORS.items()}


def _flavor(variable: str) -> str:
    flavor = os.environ.get(variable)
    if flavor not in _FAMILIES:
        raise SystemExit(
            f"swarm-matrix: {variable} must be one of {sorted(_FAMILIES)}, "
            f"not {flavor!r}"
        )
    return flavor


def ip_flavor_switch() -> tuple[str, str]:
    """Read the flavor switch of the drill.

    Returns:
        ``("", "")`` when INFINITO_IP_FLAVOR_FROM and INFINITO_IP_FLAVOR_TO are
        both unset or empty; otherwise the flavor of the first deploy and the
        flavor the update pass switches to with ``--migrate``.

    Raises:
        SystemExit: only one of them is set, either names no flavor, both name
            the same flavor, or INFINITO_IP_FLAVOR, the flavor of the lab, is
            not ``standard``.
    """
    if not os.environ.get("INFINITO_IP_FLAVOR_FROM") and not os.environ.get(
        "INFINITO_IP_FLAVOR_TO"
    ):
        return "", ""
    source = _flavor("INFINITO_IP_FLAVOR_FROM")
    target = _flavor("INFINITO_IP_FLAVOR_TO")
    if source == target:
        raise SystemExit(
            f"swarm-matrix: INFINITO_IP_FLAVOR_FROM and INFINITO_IP_FLAVOR_TO "
            f"both name {source!r}; a switch needs two flavors"
        )
    if _flavor("INFINITO_IP_FLAVOR") != "standard":
        raise SystemExit(
            "swarm-matrix: a flavor switch needs the dual-stack lab of "
            "INFINITO_IP_FLAVOR=standard"
        )
    return source, target


def with_ip_flavor(overrides: dict) -> dict:
    """Lay the families of the first deploy over a round's inventory overrides.

    The first deploy takes INFINITO_IP_FLAVOR_FROM during a flavor switch
    (:func:`ip_flavor_switch`), INFINITO_IP_FLAVOR otherwise.

    Args:
        overrides: the round's overrides (`applications`, `users`, ...).

    Returns:
        The overrides unchanged for ``legacy``, which keeps the repository's
        ``NETWORK_IP_FAMILIES``; for ``standard``, with its families added.

    Raises:
        SystemExit: the flavor names no flavor, or the switch is invalid.
    """
    source, _target = ip_flavor_switch()
    flavor = source or _flavor("INFINITO_IP_FLAVOR")
    if flavor == "legacy":
        return overrides
    return {**overrides, "NETWORK_IP_FAMILIES": _FAMILIES[flavor]}


def ip_flavor_switch_args() -> list[str]:
    """Deploy arguments of the update pass that switches the flavor.

    Returns:
        ``[]`` without a switch; otherwise ``--migrate`` and an extra var that
        sets ``NETWORK_IP_FAMILIES`` to the families of INFINITO_IP_FLAVOR_TO
        over the ones the first deploy baked in.

    Raises:
        SystemExit: the switch is invalid (:func:`ip_flavor_switch`).
    """
    _source, target = ip_flavor_switch()
    if not target:
        return []
    return [
        "--migrate",
        "-e",
        json.dumps({"NETWORK_IP_FAMILIES": _FAMILIES[target]}),
    ]


def with_extra_vars(overrides: dict) -> dict:
    """Lay INFINITO_INVENTORY_EXTRA_VARS over a round's inventory overrides.

    Args:
        overrides: the round's overrides (`applications`, `users`, ...).

    Returns:
        The overrides unchanged when the variable is unset or empty, otherwise
        the JSON object merged in recursively, the variable winning per leaf.
    """
    raw = os.environ.get("INFINITO_INVENTORY_EXTRA_VARS")
    if not raw:
        return overrides
    extra = json.loads(raw)
    if not isinstance(extra, dict):
        raise SystemExit(
            "swarm-matrix: INFINITO_INVENTORY_EXTRA_VARS must be a JSON object"
        )
    return _deep_merge(overrides, extra)
