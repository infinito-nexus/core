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
     | ``web_facing`` | ``onion_sso``. ``mcp_client`` admits a role only when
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
   * ``provider`` / ``provider_key``: for ``onion_sso``, the app whose
      ``services.<provider_key>.enabled`` must also hold. Default provider_key
      ``tor``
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
    _coerce_bool,
    _compute_attachments,
    _drops_default,
    _is_consumer,
    _own_shared_net_provider,
    _shared_network_key,
    _suppress_default,
)
from utils.networks.dual_stack import IPV6_OFF_SYSCTL, ipv6_off

__all__ = [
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
) -> str:
    if node_local:
        deployment_mode = "compose"
    attachments, _ = _compute_attachments(
        registry, application_id, deployment_mode, lookup_config, lookup_database
    )
    lines: list[str] = ["networks:"]
    for att in attachments:
        if att["is_provider"] and att["topology"] == "default_net":
            continue
        lines.append(f"  {entity_name(att['role'])}:")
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
                lines.extend(_ipam_lines(application_id, lookup_config, subnet6))
        elif is_own_shared_net_provider:
            lines.append("    driver: bridge")
        else:
            ipam = _ipam_lines(application_id, lookup_config, subnet6)
            if ipam:
                if own_entity:
                    lines.append(f"    name: {own_entity}")
                lines.append("    driver: bridge")
                lines.extend(ipam)

    if len(lines) == 1:
        return ""

    return "\n".join(lines) + "\n"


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
    aliases: list[str] | None = None,
    ipv4_address: str = "",
    subnet6_of: Callable[[str, str], str] | None = None,
) -> str:
    """The ``networks:`` attachment of one service, 4-space indented by the caller.

    Args:
        application_id: the role whose service is rendered.
        deployment_mode: compose or swarm.
        registry: service registry built from the merged applications.
        entity_name: maps a role to its network's entity name.
        lookup_config: config value accessor.
        lookup_database: database value accessor.
        provider_self_alias: whether the provider's own alias lands on its network.
        node_local: render the compose shape in swarm.
        own_network_only: drop the networks the role joins as a consumer.
        aliases: extra names on the role's default network.
        ipv4_address: fixed address on the role's own network, compose only.
        subnet6_of: what :func:`utils.networks.dual_stack.role_subnet6` returns
            for a role and a deployment mode; given, a service that
            :func:`utils.networks.dual_stack.ipv6_off` names also gets the
            ``sysctls:`` block that keeps its IPv6 off.

    Returns:
        The block, starting with a newline; empty when the service joins no
        network.
    """
    if node_local:
        deployment_mode = "compose"
    attachments, default_aliases = _compute_attachments(
        registry, application_id, deployment_mode, lookup_config, lookup_database
    )
    if aliases:
        default_aliases = list(dict.fromkeys([*default_aliases, *aliases]))
    pin = ipv4_address if deployment_mode == "compose" else ""
    pinned = False
    joined: list[str] = []
    lines: list[str] = ["networks:"]
    for att in attachments:
        if att["is_provider"] and att["topology"] == "default_net":
            continue
        if own_network_only and not att["is_provider"]:
            continue
        joined.append(att["role"])
        lines.append(f"  {entity_name(att['role'])}:")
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

    if not own_network_only and not _drops_default(
        application_id, attachments, lookup_database
    ):
        joined.append(application_id)
        if default_aliases:
            lines.append("  default:")
            lines.append("    aliases:")
            lines.extend(f"      - {alias}" for alias in default_aliases)
        else:
            lines.append("  default:")

    if len(lines) == 1:
        return ""

    if subnet6_of is not None and ipv6_off(
        application_id,
        joined,
        subnet6_of=lambda role: subnet6_of(role, deployment_mode),
        lookup_config=lookup_config,
    ):
        lines.extend(["sysctls:", f'  {IPV6_OFF_SYSCTL}: "1"'])

    return "\n" + "\n".join(lines)
