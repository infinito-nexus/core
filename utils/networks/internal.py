"""The role-private networks without a route out, and the MTU of a bridge."""

from __future__ import annotations

from utils.modes import COMPOSE, SWARM, require_arm

BRIDGE_MTU_OPTION = "com.docker.network.driver.mtu"
BRIDGE_GATEWAY_MODE_OPTION = "com.docker.network.bridge.gateway_mode_ipv4"
ISOLATED_GATEWAY_MODE = "isolated"


def bridge_mtu_lines(bridge_mtu: int | None) -> list[str]:
    """
    Args:
        bridge_mtu: MTU of the bridge network being rendered, or None.

    Returns:
        Its ``driver_opts`` lines, or none when ``bridge_mtu`` is None.
    """
    if bridge_mtu is None:
        return []
    return ["    driver_opts:", f'      {BRIDGE_MTU_OPTION}: "{bridge_mtu}"']


def check_internal_name(name: str) -> None:
    """
    Args:
        name: the name a caller gives a role-private network.

    Raises:
        ValueError: it is empty, ``default``, or holds more than letters, digits
            and dashes.
    """
    if not name or name == "default" or not name.replace("-", "").isalnum():
        raise ValueError(f"no valid internal network name: {name!r}")


def close_networks(
    lines: list[str],
    internal: tuple[str, ...],
    deployment_mode: str,
    swarm_encrypted: bool,
    bridge_mtu: int | None = None,
) -> str:
    """
    Args:
        lines: the ``networks:`` block rendered so far.
        internal: role-private networks to define after it, each without a
            route out; a bridge also without an address on the host, so its
            members cannot reach a host service at the bridge gateway.
        deployment_mode: compose or swarm.
        swarm_encrypted: encrypt the overlay of each internal network.
        bridge_mtu: MTU each internal bridge carries; None leaves Docker's
            1500.

    Returns:
        The whole block, or ``""`` when it defines no network.
    """
    require_arm(deployment_mode, (COMPOSE, SWARM), "close_networks")
    for name in internal:
        check_internal_name(name)
        lines.append(f"  {name}:")
        if deployment_mode == SWARM:
            lines.append("    driver: overlay")
            lines.append("    driver_opts:")
            lines.append(f'      encrypted: "{"true" if swarm_encrypted else "false"}"')
        else:
            lines.append("    driver: bridge")
            lines.extend(bridge_mtu_lines(bridge_mtu) or ["    driver_opts:"])
            lines.append(
                f'      {BRIDGE_GATEWAY_MODE_OPTION}: "{ISOLATED_GATEWAY_MODE}"'
            )
        lines.append("    internal: true")
    if len(lines) == 1:
        return ""
    return "\n".join(lines) + "\n"
