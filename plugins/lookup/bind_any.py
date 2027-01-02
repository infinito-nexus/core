"""Lookup ``bind_any``: the wildcard binds of a role's services inside their container.

Usage:

    listen_address: "{{ lookup('bind_any', application_id) }}"
    address = "{{ lookup('bind_any', application_id, container_port) }}"
    bind {{ query('bind_any', application_id, families=True) | join(' ') }}
    {% for target in query('bind_any', application_id, 80, families=True) %}
    --host "{{ lookup('bind_any', application_id, all_families='') }}"

Args:
    application_id: the role whose network decides the families.
    port: optional; joins every wildcard with this port.
    families: ``True`` returns one wildcard per family, for software whose
        IPv6 socket is ``IPV6_V6ONLY`` (nginx, asyncio, Redis): ``0.0.0.0``,
        then ``::`` while the network is dual-stack. With a port the entries
        are nginx ``listen`` targets: the bare port, which nginx binds on every
        IPv4 address, then ``[::]:<port>``.
    always: ``True`` renders the IPv6 wildcard whatever the network, for binds
        that ``main`` renders as literal ``::`` in every flavor.
    all_families: the software's own token for every family, returned while
        the network is dual-stack instead of ``0.0.0.0`` (uvicorn: ``''``).

Returns:
    Without ``families`` one entry: ``::`` while the network is dual-stack and
    ``0.0.0.0`` otherwise, for software whose ``::`` socket accepts IPv4 too
    (Go); with a port ``[::]:<port>`` or ``0.0.0.0:<port>``. ``legacy``
    renders the IPv4 values, so it stays unchanged, and a kernel booted with
    ``ipv6.disable=1`` keeps working.
"""

from __future__ import annotations

from ipaddress import IPv4Address, IPv6Address
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.networks.lookup_context import build_context, context_subnet6

BIND_ANY_IPV4 = str(IPv4Address(0))
BIND_ANY_DUAL_STACK = str(IPv6Address(0))
PORTS = range(1, 65536)
OPTIONS = frozenset({"families", "always", "all_families"})
USAGE = (
    "lookup('bind_any', <application id>[, <port>]"
    "[, families=<bool>][, always=<bool>][, all_families=<token>])"
)


def _port(term: Any) -> int:
    text = str(term).strip()
    if not text.isdigit() or int(text) not in PORTS:
        raise AnsibleError(f"{USAGE}: {term!r} is not a TCP or UDP port")
    return int(text)


def _flag(kwargs: dict[str, Any], name: str) -> bool:
    value = kwargs.get(name, False)
    if not isinstance(value, bool):
        raise AnsibleError(f"{USAGE}: {name} must be a boolean, got {value!r}")
    return value


def _wildcards(dual: bool, port: int | None) -> list[str]:
    if port is None:
        return [BIND_ANY_IPV4, BIND_ANY_DUAL_STACK] if dual else [BIND_ANY_IPV4]
    ipv4 = str(port)
    return [ipv4, f"[{BIND_ANY_DUAL_STACK}]:{port}"] if dual else [ipv4]


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        if not terms or len(terms) > 2 or not str(terms[0]).strip():
            raise AnsibleError(
                f"{USAGE} expects an application id and an optional port"
            )
        unknown = sorted(set(kwargs) - OPTIONS)
        if unknown:
            raise AnsibleError(f"{USAGE}: unknown option {', '.join(unknown)}")
        application_id = str(terms[0]).strip()
        port = _port(terms[1]) if len(terms) == 2 else None
        families = _flag(kwargs, "families")
        always = _flag(kwargs, "always")
        token = kwargs.get("all_families")
        if token is not None:
            if not isinstance(token, str):
                raise AnsibleError(f"{USAGE}: all_families must be a string")
            if port is not None or families or always:
                raise AnsibleError(
                    f"{USAGE}: all_families takes no port, families or always"
                )
        if always:
            dual = True
        else:
            ctx = build_context(self, variables)
            try:
                dual = bool(context_subnet6(ctx, application_id, ctx.deployment_mode))
            except AnsibleError as exc:
                raise AnsibleError(f"bind_any: {exc}") from exc
        if token is not None:
            return [token if dual else BIND_ANY_IPV4]
        if families:
            return _wildcards(dual, port)
        address = BIND_ANY_DUAL_STACK if dual else BIND_ANY_IPV4
        if port is None:
            return [address]
        host = f"[{address}]" if dual else address
        return [f"{host}:{port}"]
