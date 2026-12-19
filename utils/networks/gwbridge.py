"""Match a swarm node's ``docker_gwbridge`` to the flavor ``NETWORK_IP_FAMILIES`` selects."""

from __future__ import annotations

PROBE_ABSENT = ""
PROBE_IPV4_ONLY = "false"
PROBE_DUAL_STACK = "true"

ACTION_KEEP = ""
ACTION_CREATE = "create"
ACTION_REPLACE = "replace"


def gateway_action(probe: str, ipv6_active: bool) -> str:
    """What one node's ``docker_gwbridge`` needs before the node runs swarm tasks.

    Args:
        probe: the ``{{.IPv6}}`` column of the node's ``docker_gwbridge``:
            ``true``, ``false``, or empty when the node holds none yet.
        ipv6_active: whether ``NETWORK_IP_FAMILIES`` holds ``ipv6``.

    Returns:
        ``replace`` when the bridge holds the other flavor's families: no IPv6
        in ``standard``, where the ``mode: host`` ports of the edge need it, or
        IPv6 in ``legacy``, where every overlay container would gain an IPv6
        route through it. ``create`` when ``standard`` finds no bridge, because
        Docker would create an IPv4-only one. Empty otherwise.

    Raises:
        ValueError: the probe is none of the three.
    """
    if probe not in (PROBE_ABSENT, PROBE_IPV4_ONLY, PROBE_DUAL_STACK):
        raise ValueError(f"unexpected docker_gwbridge probe {probe!r}")
    if not ipv6_active:
        return ACTION_REPLACE if probe == PROBE_DUAL_STACK else ACTION_KEEP
    if probe == PROBE_ABSENT:
        return ACTION_CREATE
    if probe == PROBE_IPV4_ONLY:
        return ACTION_REPLACE
    return ACTION_KEEP
