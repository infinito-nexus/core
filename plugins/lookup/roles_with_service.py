"""Enumerate consumer roles for a given service.

Returns ``[{id, canonical_domain, canonical_url, iframe}, …]`` for every
role whose merged applications config declares
``services.<service>.{enabled, shared}`` as truthy. ``iframe`` reflects
``services.<service>.iframe`` (defaulting to ``enabled``) so consumers
can tell embeddable cards from those that must open in a new tab.

``canonical_domain`` is the host of ``canonical_url``, not the configured
domain, so both follow the onion substitution a Tor deployment applies. A
consumer that compares it against what a page actually renders would
otherwise never match on an onion host.

For the ``dashboard`` service a role MAY name ``services.dashboard.card:
<key>``; its entry then carries ``domains.canonical.<key>`` in the network of
the vhost being rendered instead of the primary domain, so the tile target
matches the card ``docker_cards`` renders. Roles other than
``web-app-*`` have no card, so the ``dashboard`` list leaves them out.

A role keeps declaring the service for inventory completeness but can
opt out of this consumer-target list by setting
``services.<service>.scrape: false`` or ``services.<service>.track: false``.
``scrape: false`` is used by 301-redirect-only vhosts that declare
``services.prometheus`` (so the role-wiring contract stays satisfied) yet
never serve a request through lua-resty-prometheus, so they emit no
``app="<role>"`` label and have no scrape target. ``track: false`` is the
symmetric matomo opt-out: static-file (autoindex) and 301-redirect vhosts
that declare ``services.matomo`` keep the role-wiring intact but carry no
user-facing HTML page worth a ``_paq`` tracker, so they are dropped from
``MATOMO_TARGET_ROLES_JSON`` and the matomo tracker e2e contract.

Kwargs:
    scope: ``host`` (default) restricts to roles in ``group_names``;
        ``deployment`` restricts to roles present anywhere in ``groups``,
        which is what a container-network consumer can actually reach;
        ``all`` returns every declaring role, deployed or not.
    include_headless: ``True`` also returns declaring roles without a
        canonical domain, with empty ``canonical_domain`` and
        ``canonical_url``.
    network: opt-in network filter. When set, only roles whose page renders
        in that network are returned: ``canonical_domain`` lies in it and
        ``lookup('network_handover', id, canonical_domain)`` is false. This
        drops the SSO provider, whose URL never leaves its canonical network,
        and a ``handover`` sibling, which only redirects to another network.
    direction: opt-in MCP filter. When set (``server``/``client``/``both``),
        only roles whose block declares that ``direction`` (or ``both``)
        are returned, and each entry additionally carries ``transport``,
        ``auth``, ``auth_subject``, ``implementation``, ``credential`` (``owner``/``source``/
        ``key``), ``allowed_consumers``, ``supported_transports``,
        ``supported_auths`` and an ``endpoint`` dict
        (``service_key``, ``path``, ``port`` taken from the
        referenced service's ``ports.internal`` and only then ``ports.local``:
        the entry is consumed to build a container-network URL, where a
        host-published port is always the wrong one).
        Callers that omit ``direction`` keep the original 4-key entries.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.domains.primary_domain import get_primary_domain
from utils.networks.reachability import network, network_of
from utils.roles.applications.dashboard import (
    CARD_ROLE_PREFIX,
    DASHBOARD_SERVICE,
    card_fits_frame,
    card_target_key,
    card_target_url,
)
from utils.roles.applications.mcp import (
    DEFAULT_MCP_TRANSPORT,
    declared_mcp_consumers,
    derive_allowed_consumers,
)
from utils.roles.entity.name import entity_name

if TYPE_CHECKING:
    from collections.abc import Sequence


def _resolve_endpoint_port(
    services: dict[str, Any], endpoint: dict[str, Any]
) -> int | None:
    service_key = endpoint.get("service_key")
    port_key = endpoint.get("port_key")
    if not service_key or not port_key:
        return None
    target = services.get(str(service_key))
    if not isinstance(target, dict):
        return None
    ports = target.get("ports")
    if not isinstance(ports, dict):
        return None
    for namespace in ("internal", "local"):
        ns = ports.get(namespace)
        if isinstance(ns, dict) and port_key in ns:
            try:
                return int(ns[port_key])
            except (TypeError, ValueError):
                return None
    return None


def _resolve_canonical_domain(role_id: str, app_config: dict[str, Any]) -> str:
    domains = app_config.get("domains")
    if not isinstance(domains, dict) or not domains.get("canonical"):
        return ""
    return get_primary_domain({role_id: domains["canonical"]}, role_id)


def _resolve_named_canonical_domain(
    role_id: str, app_config: dict[str, Any], key: str
) -> str:
    """Return the domain ``domains.canonical.<key>`` of one role.

    Args:
        role_id: the role whose domains are read.
        app_config: the role's merged applications entry.
        key: the named canonical, e.g. ``element``.

    Raises:
        AnsibleError: the role declares no such named canonical.
    """
    domains = app_config.get("domains")
    canonical = domains.get("canonical") if isinstance(domains, dict) else None
    domain = canonical.get(key) if isinstance(canonical, dict) else None
    if not isinstance(domain, str) or not domain:
        raise AnsibleError(
            f"roles_with_service: '{role_id}' has no canonical '{key}' "
            f"(available: {sorted(canonical) if isinstance(canonical, dict) else []})"
        )
    return domain


def _deployed_roles(scope: str, vars_: dict[str, Any]) -> set[str] | None:
    """Return the role ids the scope admits, or None for no restriction.

    Args:
        scope: ``host``, ``deployment`` or ``all``.
        vars_: the templating variables, carrying ``group_names``/``groups``.
    """
    if scope == "all":
        return None
    if scope == "deployment":
        groups = vars_.get("groups")
        if not isinstance(groups, dict):
            return None
        return {str(name) for name, hosts in groups.items() if hosts}
    names = vars_.get("group_names")
    if not isinstance(names, (list, tuple, set)) or not names:
        return None
    return {str(name) for name in names}


def _renders_in(
    pass_network: str,
    role_id: str,
    domain: str,
    handover_lookup: Any,
    variables: dict[str, Any] | None,
) -> bool:
    """Return whether the page of ``role_id`` at ``domain`` renders in a network.

    Args:
        pass_network: the network the page must render in.
        role_id: the consumer role.
        domain: the host the consumer entry points at, ``""`` when headless.
        handover_lookup: the ``network_handover`` lookup.
        variables: the templating variables.
    """
    if not domain or network_of(domain) != pass_network:
        return False
    return not handover_lookup.run([role_id, domain], variables=variables)[0]


class LookupModule(LookupBase):
    def run(
        self,
        terms: Sequence[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        terms = list(terms or [])
        if len(terms) != 1:
            raise AnsibleError(
                "roles_with_service: expected exactly one term — the "
                "service name (e.g. 'dashboard', 'prometheus', 'matomo')."
            )
        service_name = str(terms[0]).strip()
        if not service_name:
            raise AnsibleError("roles_with_service: service name must be non-empty")

        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        payload = lookup_loader.get(
            "applications", loader=self._loader, templar=getattr(self, "_templar", None)
        )
        applications = payload.run([], variables=vars_, lazy=True)[0]

        scope = str(kwargs.get("scope", "host")).strip().lower()
        topic = kwargs.get("topic")
        direction_raw = kwargs.get("direction")
        direction = (
            str(direction_raw).strip().lower() if direction_raw is not None else None
        )
        services_by_role: dict[str, Any] = {}
        if direction is not None:
            services_by_role = {
                role_id: config.get("services")
                for role_id, config in payload.run(
                    [], variables=vars_, paths=(("services",),)
                )[0].items()
                if isinstance(config, dict)
            }
        consumers = declared_mcp_consumers(services_by_role)
        deployed = _deployed_roles(scope, vars_)
        include_headless = bool(kwargs.get("include_headless", False))
        pass_network = kwargs.get("network")
        handover_lookup = None
        if pass_network is not None:
            pass_network = str(pass_network).strip()
            try:
                network(pass_network)
            except ValueError as exc:
                raise AnsibleError(f"roles_with_service: {exc}") from exc
            handover_lookup = lookup_loader.get(
                "network_handover", loader=self._loader, templar=self._templar
            )

        tls_lookup = lookup_loader.get(
            "tls", loader=self._loader, templar=self._templar
        )
        lists_dashboard_cards = not topic and service_name == DASHBOARD_SERVICE

        blocks = applications
        if deployed is None:
            path = (str(topic),) if topic else ("services", service_name)
            blocks = payload.run([], variables=vars_, paths=(path,))[0]

        results: list[dict[str, Any]] = []
        for role_id in applications:
            if deployed is not None and str(role_id) not in deployed:
                continue
            app_config = blocks[role_id]
            if not isinstance(app_config, dict):
                continue
            services = app_config.get("services")
            if not isinstance(services, dict):
                services = {}
            block = app_config.get(topic) if topic else services.get(service_name)
            if not isinstance(block, dict):
                continue
            if not bool(block.get("enabled")):
                continue
            if not bool(block.get("shared")):
                continue
            if block.get("scrape") is False:
                continue
            if block.get("track") is False:
                continue
            if direction is not None:
                block_direction = str(block.get("direction") or "").strip().lower()
                if block_direction not in (direction, "both"):
                    continue
            if entity_name(str(role_id)) == service_name:
                continue
            if lists_dashboard_cards and not str(role_id).startswith(CARD_ROLE_PREFIX):
                continue
            app_config = applications[role_id]
            services = app_config.get("services")
            if not isinstance(services, dict):
                services = {}
            canonical = _resolve_canonical_domain(str(role_id), app_config)
            if not canonical and direction is None and not include_headless:
                continue
            card_key = (
                card_target_key(str(role_id), block) if lists_dashboard_cards else ""
            )
            canonical_url = ""
            if card_key:
                canonical = _resolve_named_canonical_domain(
                    str(role_id), app_config, card_key
                )
                canonical_url = card_target_url(
                    str(role_id),
                    card_key,
                    vars_,
                    loader=self._loader,
                    templar=self._templar,
                )
            elif canonical:
                resolved = tls_lookup.run(
                    [str(role_id), "url.base"], variables=variables
                )
                canonical_url = str(resolved[0]).rstrip("/")
            if canonical_url:
                canonical = urlsplit(canonical_url).hostname or canonical
            if handover_lookup is not None and not _renders_in(
                pass_network, str(role_id), canonical, handover_lookup, variables
            ):
                continue
            iframe = (
                bool(block["iframe"])
                if "iframe" in block
                else bool(block.get("enabled"))
            )
            if lists_dashboard_cards and iframe:
                iframe = card_fits_frame(
                    str(role_id),
                    canonical_url,
                    vars_,
                    loader=self._loader,
                    templar=self._templar,
                )
            entry: dict[str, Any] = {
                "id": str(role_id),
                "canonical_domain": canonical,
                "canonical_url": canonical_url,
                "iframe": iframe,
            }
            if direction is not None:
                endpoint = block.get("endpoint")
                endpoint = endpoint if isinstance(endpoint, dict) else {}
                credential = block.get("credential")
                credential = credential if isinstance(credential, dict) else {}
                entry["transport"] = str(
                    block.get("transport") or DEFAULT_MCP_TRANSPORT
                )
                entry["auth"] = block.get("auth")
                entry["auth_subject"] = block.get("auth_subject")
                entry["implementation"] = block.get("implementation")
                entry["credential"] = {
                    "owner": credential.get("owner"),
                    "source": credential.get("source"),
                    "key": credential.get("key"),
                }
                entry["allowed_consumers"] = derive_allowed_consumers(
                    str(role_id), services_by_role, consumers
                )
                tools = block.get("tools")
                tools = tools if isinstance(tools, dict) else {}
                entry["tools"] = list(tools.get("allowlist") or [])
                entry["mutating"] = (
                    []
                    if tools.get("mutating_tools_enabled")
                    else list(tools.get("mutating") or [])
                )
                entry["supported_transports"] = list(
                    block.get("supported_transports") or []
                )
                entry["supported_auths"] = list(block.get("supported_auths") or [])
                entry["endpoint"] = {
                    "service_key": endpoint.get("service_key"),
                    "path": endpoint.get("path"),
                    "port": _resolve_endpoint_port(services, endpoint),
                }
            results.append(entry)

        results.sort(key=lambda r: r["id"])
        return [results]
