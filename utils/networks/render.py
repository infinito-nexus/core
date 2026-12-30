"""Pure-Python rendering of compose networks blocks fed by the service_registry.

Two callable surfaces, mirroring what `roles/sys-svc-compose/templates/networks.yml.j2`
and `roles/sys-svc-container/templates/networks.yml.j2` used to emit:

* :func:`render_compose_networks` -> top-level ``networks:`` block (column 0)
* :func:`render_container_networks` -> per-service ``networks:`` attachment (4-space indent)

The schema lives at ``meta/networks.yml.overlay`` per provider role,
discovered into the service_registry by ``discover_role_services``. Keys:

* ``modes``: list of DEPLOYMENT_MODE values where this overlay applies
* ``topology``: ``shared_net`` | ``default_net``. Absent = beacon-only (no attachment)
* ``aliases``: list of DNS aliases. Default: ``[entity_name]`` for shared_net, ``[]`` for default_net
* ``consumer``: optional override
   * ``kind``: ``services_flags`` (default) | ``database`` | ``mcp_client``
     | ``web_facing``, or a list of them.
     ``mcp_client`` admits a role only when
     its ``mcp.direction`` is ``client`` or ``both`` AND it declares
     ``services.<own-entity>.mcp_consumer: true`` without the provider
     refusing it through ``mcp_consumer: false`` on that same entry, so a
     provider's network carries the clients
     it admitted rather than every client in the deployment. Being a client is
     not an admission: without the second condition one admission anywhere
     reaches every provider that opens its overlay.
   * ``key``: services.<key>.* lookup base. Default: provides or entity_name
   * ``flags``: list of flags to AND. Default: ``[enabled, shared]``
      (``services_flags`` only)
* ``stream_relay``: ``switch`` (a config path on the provider), ``ports``
   (the ``ports.public`` protocols the reverse proxy listens on and publishes
   in host mode, through ``lookup('stream_relay_ports')``) and ``index`` (the
   relay network's slot in the role index pool, narrowed by ``prefixlen``
   like ``local``). All three are required.
   While the switch is true and the reverse proxy's own overlay applies in the
   mode, the provider and the reverse proxy join ``<entity>-relay`` and no
   other role does, independent of ``modes`` and ``topology``. The provider
   carries its entity name as alias there. That network is not a role network:
   :func:`compute_external_network_roles` leaves it out, so neither the
   pre-created role overlays nor ``proxy_hops`` change with the switch. A
   switch that is on in a mode of ``UNPROVEN_STREAM_RELAY_MODES`` fails every
   network lookup of the provider and the reverse proxy.
* ``proxy_resolvable``: beacon flag - the harvested aliases get attached to
   every ``default_net`` provider and every ``collect_proxy_resolvable``
   provider in the same mode.
* ``proxy_aliases``: aliases the beacon exposes for harvesting; falls back
   to ``aliases``. Set it when the overlay also has a topology whose own
   ``aliases`` (e.g. the entity name) must NOT land on the proxy.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable


from utils.networks.attachments import (
    STREAM_RELAY,
    _coerce_bool,
    _compute_attachments,
    _drops_default,
    _is_consumer,
    _own_shared_net_provider,
    _shared_network_key,
    _suppress_default,
)
from utils.networks.dual_stack import with_ipv6_off
from utils.networks.proxy import REVERSE_PROXY_APPLICATION_ID

BRIDGE_MTU_OPTION = "com.docker.network.driver.mtu"
BRIDGE_GATEWAY_MODE_OPTION = "com.docker.network.bridge.gateway_mode_ipv4"
ISOLATED_GATEWAY_MODE = "isolated"

__all__ = [
    "BRIDGE_MTU_OPTION",
    "_coerce_bool",
    "_compute_attachments",
    "_is_consumer",
    "_own_shared_net_provider",
    "_suppress_default",
    "compute_external_network_roles",
    "render_compose_networks",
    "render_container_networks",
    "shared_network_compose_key",
]


def shared_network_compose_key(
    *,
    application_id: str,
    deployment_mode: str,
    registry: dict[str, dict[str, Any]],
    entity_name: Callable[[str], str],
    lookup_config: Callable[[str, str, Any], Any],
    lookup_database: Callable[[str, str], Any],
    node_local: bool = False,
) -> str:
    """Key under which the pre-created ``<entity>`` network appears in the
    rendered compose file, which is what docker compose stores in the
    ``com.docker.compose.network`` label. An app that provides its own
    ``shared_net`` gets that network under its entity key and renders a separate
    unnamed ``default``; every other app renders ``default`` with the entity as
    its name. :func:`render_compose_networks` derives its own branch from this
    same call, so the label a caller stamps cannot drift from what is rendered.

    Args:
        application_id: role the network belongs to.
        deployment_mode: compose or swarm.
        registry: service registry built from the merged applications.
        entity_name: role id to entity name.
        lookup_config: config value accessor.
        lookup_database: database value accessor.
        node_local: render as compose regardless of deployment_mode.
    """
    if node_local:
        deployment_mode = "compose"
    attachments, _ = _compute_attachments(
        registry, application_id, deployment_mode, lookup_config, lookup_database
    )
    return _shared_network_key(attachments, entity_name(application_id), entity_name)


def compute_external_network_roles(
    *,
    application_id: str,
    deployment_mode: str,
    registry: dict[str, dict[str, Any]],
    lookup_config: Callable[[str, str, Any], Any],
    lookup_database: Callable[[str, str], Any],
) -> list[str]:
    """Provider role names whose overlay ``render_compose_networks`` emits as
    ``external: true`` for ``application_id``. Mirrors the attachment filter in
    :func:`render_compose_networks` (every attachment except a ``default_net``
    the app provides itself). Used to pre-create those swarm overlays before
    ``docker stack deploy``: a consumer can reference a shared provider's
    network without that provider role having run in the same play, so the
    overlay would otherwise be missing at deploy time.
    """
    attachments, _ = _compute_attachments(
        registry, application_id, deployment_mode, lookup_config, lookup_database
    )
    roles: list[str] = []
    for att in attachments:
        if att["is_provider"] and att["topology"] == "default_net":
            continue
        if att["topology"] == STREAM_RELAY:
            continue
        role = att["role"]
        if role not in roles:
            roles.append(role)
    return roles


def _ipam_lines(
    application_id: str,
    lookup_config: Callable[[str, str, Any], Any],
    subnet6: str,
) -> list[str]:
    """Render the ipam block of the role's own network.

    Args:
        application_id: the role whose ``networks.local`` is rendered.
        lookup_config: resolves a config path of ``application_id``.
        subnet6: what :func:`utils.networks.dual_stack.role_subnet6` returns
            for ``application_id``.

    Returns:
        The ``enable_ipv6`` flag when ``subnet6`` is set, then the ipam block
        with the IPv4 subnet and, in that case, the IPv6 one; no lines without
        an IPv4 subnet.
    """
    subnet = lookup_config(application_id, "networks.local.subnet", "")
    if not subnet:
        return []
    lines = ["    enable_ipv6: true"] if subnet6 else []
    lines += [
        "    ipam:",
        "      driver: default",
        "      config:",
        f"        - subnet: {subnet}",
    ]
    if subnet6:
        lines.append(f"        - subnet: {subnet6}")
    return lines


def _bridge_mtu_lines(bridge_mtu: int | None) -> list[str]:
    """
    Args:
        bridge_mtu: MTU of the bridge network being rendered, or None.

    Returns:
        Its ``driver_opts`` lines, or none when ``bridge_mtu`` is None.
    """
    if bridge_mtu is None:
        return []
    return ["    driver_opts:", f'      {BRIDGE_MTU_OPTION}: "{bridge_mtu}"']


def _close_networks(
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
    for name in internal:
        _check_internal_name(name)
        lines.append(f"  {name}:")
        if deployment_mode == "swarm":
            lines.append("    driver: overlay")
            lines.append("    driver_opts:")
            lines.append(f'      encrypted: "{"true" if swarm_encrypted else "false"}"')
        else:
            lines.append("    driver: bridge")
            lines.extend(_bridge_mtu_lines(bridge_mtu) or ["    driver_opts:"])
            lines.append(
                f'      {BRIDGE_GATEWAY_MODE_OPTION}: "{ISOLATED_GATEWAY_MODE}"'
            )
        lines.append("    internal: true")
    if len(lines) == 1:
        return ""
    return "\n".join(lines) + "\n"


def _check_internal_name(name: str) -> None:
    if not name or name == "default" or not name.replace("-", "").isalnum():
        raise ValueError(f"no valid internal network name: {name!r}")


def render_compose_networks(
    *,
    application_id: str,
    deployment_mode: str,
    registry: dict[str, dict[str, Any]],
    entity_name: Callable[[str], str],
    lookup_config: Callable[[str, str, Any], Any],
    lookup_database: Callable[[str, str], Any],
    swarm_encrypted: bool = True,
    node_local: bool = False,
    subnet6: str = "",
    internal: tuple[str, ...] = (),
    internal_only: bool = False,
    bridge_mtu: int | None = None,
) -> str:
    """
    Args:
        application_id: role the compose file belongs to.
        deployment_mode: compose or swarm.
        registry: service registry built from the merged applications.
        entity_name: role id to entity name.
        lookup_config: config value accessor.
        lookup_database: database value accessor.
        swarm_encrypted: encrypt the swarm overlays.
        node_local: render as compose regardless of deployment_mode.
        subnet6: what :func:`utils.networks.dual_stack.role_subnet6` returns
            for ``application_id``; set, the role's own bridge is
            dual-stack. The overlay of a stack stays IPv4.
        internal: role-private networks without a route out, defined after
            the role's own networks.
        internal_only: define the ``internal`` networks alone, for a compose
            project of its own whose ``default`` network compose creates.
        bridge_mtu: MTU every bridge network carries, ``default`` and
            ``internal`` alike, the nested daemon's MTU under
            Docker-in-Docker; None leaves Docker's 1500.

    Returns:
        The top-level ``networks:`` block, or ``""`` when it holds none.
    """
    if node_local:
        deployment_mode = "compose"
    if internal_only:
        lines = ["networks:"]
        if deployment_mode != "swarm" and bridge_mtu is not None:
            lines.append("  default:")
            lines.extend(_bridge_mtu_lines(bridge_mtu))
        return _close_networks(
            lines, tuple(internal), deployment_mode, swarm_encrypted, bridge_mtu
        )
    attachments, _ = _compute_attachments(
        registry, application_id, deployment_mode, lookup_config, lookup_database
    )
    lines: list[str] = ["networks:"]
    for att in attachments:
        if att["is_provider"] and att["topology"] == "default_net":
            continue
        lines.append(f"  {att.get('network') or entity_name(att['role'])}:")
        lines.append("    external: true")

    own_entity = entity_name(application_id)
    is_own_shared_net_provider = (
        _shared_network_key(attachments, own_entity, entity_name) == own_entity
    )
    if not _drops_default(application_id, attachments, lookup_database):
        lines.append("  default:")
        if deployment_mode == "swarm":
            if not is_own_shared_net_provider and own_entity:
                lines.append(f"    name: {own_entity}")
            lines.append("    driver: overlay")
            lines.append("    attachable: true")
            lines.append("    driver_opts:")
            lines.append(f'      encrypted: "{"true" if swarm_encrypted else "false"}"')
            if not is_own_shared_net_provider:
                lines.extend(_ipam_lines(application_id, lookup_config, ""))
        else:
            if is_own_shared_net_provider:
                lines.append("    driver: bridge")
            else:
                ipam = _ipam_lines(application_id, lookup_config, subnet6)
                if ipam:
                    if own_entity:
                        lines.append(f"    name: {own_entity}")
                    lines.append("    driver: bridge")
                    lines.extend(ipam)
            lines.extend(_bridge_mtu_lines(bridge_mtu))

    return _close_networks(
        lines, tuple(internal), deployment_mode, swarm_encrypted, bridge_mtu
    )


def render_container_networks(
    *,
    application_id: str,
    deployment_mode: str,
    registry: dict[str, dict[str, Any]],
    entity_name: Callable[[str], str],
    lookup_config: Callable[[str, str, Any], Any],
    lookup_database: Callable[[str, str], Any],
    provider_self_alias: bool = True,
    node_local: bool = False,
    own_network_only: bool = False,
    reverse_proxy: bool = False,
    internal: str | None = None,
    egress: bool = False,
    serves: tuple[str, ...] = (),
    aliases: list[str] | None = None,
    reach: tuple[str, ...] = (),
    ipv4_address: str = "",
    subnet6_of: Callable[[str, str], str] | None = None,
    ipv6: bool = True,
) -> str:
    """
    Args:
        application_id: role the service belongs to.
        deployment_mode: compose or swarm.
        registry: service registry built from the merged applications.
        entity_name: role id to entity name.
        lookup_config: config value accessor.
        lookup_database: database value accessor.
        provider_self_alias: carry the provider's own alias.
        node_local: render as compose regardless of deployment_mode.
        own_network_only: join only the networks the role provides.
        reverse_proxy: with ``own_network_only``, also join the reverse
            proxy's network, for a service a vhost forwards to.
        internal: a role-private network without a route out, which the
            service then joins in place of every role network.
        egress: with ``internal``, also join ``default``, without an alias,
            as the one route out of the internal network's members.
        serves: role-private internal networks the service joins next to
            its role networks, so their members reach it by service name.
        aliases: extra names of the service on the role's default network.
        reach: with ``egress``, the hosts the egress forwards to; it also
            joins each role network named like one of them, so it reaches a
            provider by its service name. Hosts naming no role network are
            reached through ``default``.
        ipv4_address: fixed address on the role's own network, compose only.
        subnet6_of: what :func:`utils.networks.dual_stack.role_subnet6` returns
            for a role and a deployment mode; given, a service of a role that
            is not ``verified`` also gets the settings of
            :func:`utils.networks.dual_stack.with_ipv6_off`.
        ipv6: False keeps the service's IPv6 off on every dual-stack network
            it joins, also in a ``verified`` role, for a service whose peers
            trust only its pinned IPv4.

    Returns:
        The per-service ``networks:`` attachment, starting with a newline and
        4-space indented by the caller, or ``""`` for none. ``networks:`` is
        its last block, so a template may append further networks to it.
    """
    if node_local:
        deployment_mode = "compose"
    if internal is not None:
        _check_internal_name(internal)
        lines = ["networks:", f"  {internal}: {{}}"]
        reached: dict[str, str] = {}
        if egress:
            lines.append("  default: {}")
            if reach:
                attachments, _ = _compute_attachments(
                    registry,
                    application_id,
                    deployment_mode,
                    lookup_config,
                    lookup_database,
                )
                networks = {
                    att.get("network") or entity_name(att["role"]): att
                    for att in attachments
                    if not (att["is_provider"] and att["topology"] == "default_net")
                }
                for host in dict.fromkeys(reach):
                    if host in networks:
                        lines.append(f"  {host}: {{}}")
                        if networks[host]["topology"] != STREAM_RELAY:
                            reached[host] = networks[host]["role"]
        return with_ipv6_off(
            lines,
            application_id,
            reached,
            deployment_mode,
            subnet6_of,
            lookup_config,
            ipv6,
        )
    attachments, default_aliases = _compute_attachments(
        registry, application_id, deployment_mode, lookup_config, lookup_database
    )
    if aliases:
        default_aliases = list(dict.fromkeys([*default_aliases, *aliases]))
    pin = ipv4_address if deployment_mode == "compose" else ""
    pinned = False
    joined: dict[str, str] = {}
    lines: list[str] = ["networks:"]
    for att in attachments:
        if att["is_provider"] and att["topology"] == "default_net":
            continue
        if (
            own_network_only
            and not att["is_provider"]
            and not (reverse_proxy and att["role"] == REVERSE_PROXY_APPLICATION_ID)
        ):
            continue
        network = att.get("network") or entity_name(att["role"])
        if att["topology"] != STREAM_RELAY:
            joined[network] = att["role"]
        lines.append(f"  {network}:")
        aliases = att["aliases"]
        if att["is_provider"] and not provider_self_alias:
            aliases = []
        if pin and att["is_provider"]:
            lines.append(f"    ipv4_address: {pin}")
            pinned = True
        if aliases:
            lines.append("    aliases:")
            lines.extend(f"      - {alias}" for alias in aliases)
        elif not (pin and att["is_provider"]):
            lines.append("    {}")
    if pin and not pinned:
        raise ValueError(
            f"{application_id}: ipv4_address {pin} needs the role's own network, "
            "and the service joins none"
        )

    if isinstance(serves, str):
        raise TypeError(f"serves must list network names, not the string {serves!r}")
    for name in serves:
        _check_internal_name(name)
        lines.append(f"  {name}: {{}}")

    if not own_network_only and not _drops_default(
        application_id, attachments, lookup_database
    ):
        joined["default"] = application_id
        if default_aliases:
            lines.append("  default:")
            lines.append("    aliases:")
            lines.extend(f"      - {alias}" for alias in default_aliases)
        else:
            lines.append("  default:")

    if len(lines) == 1:
        return ""

    return with_ipv6_off(
        lines, application_id, joined, deployment_mode, subnet6_of, lookup_config, ipv6
    )
