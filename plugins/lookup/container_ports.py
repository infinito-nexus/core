"""Lookup `container_ports`: build a compose ``ports:`` block from declared ports.

Single SPOT for every published port in the repo. A term is either the short
list form or the dict form; pass one or more.

List form, unchanged::

    {{ lookup('container_ports',
              ['gitea', 'http', DOCKER_BIND_HOST],
              ['gitea', 'ssh']) | indent(4) }}

produces::

    ports:
      - "<DOCKER_BIND_HOST>:<services.gitea.ports.local.http>:<...internal.http>"
      - "<services.gitea.ports.public.ssh>:<services.gitea.ports.internal.ssh>"

The published (host) port is ``ports.local.<proto>`` when declared, else
``ports.public.<proto>``; the container port is ``ports.internal.<proto>``.

Dict form, for the shapes the list form cannot express::

    {{ lookup('container_ports',
              {'service': 'coturn', 'protocol': 'stun_turn',
               'transport': ['udp', 'tcp'], 'container': 'same'},
              {'service': 'coturn', 'protocol': 'relay', 'transport': 'udp',
               'container': 'same'},
              {'service': 'openresty', 'protocol': 'http', 'mode': 'host'},
              {'service': 'funkwhale', 'protocol': 'api',
               'publish': 'ephemeral'}) | indent(4) }}

Keys:

``service``, ``protocol``
    Required, as in the list form.
``ip``
    Host address to bind to; omit to publish on every interface.
``transport``
    ``tcp``, ``udp``, or a list of both. One list item per transport. Omit for
    compose's own default, which publishes no suffix.
``container``
    ``internal`` (default) reads ``ports.internal.<proto>``; ``same`` reuses the
    published port, for services that cannot remap (STUN/TURN, media relays).
``mode``
    ``ingress`` (default) emits the short ``"host:published:container"`` string;
    ``host`` emits the long block with ``mode: host``, which is what an edge
    role needs in swarm so the client address survives the hop. Its ``ip``
    becomes ``host_ip`` in compose; a swarm port carries no host address, so
    swarm publishes it on every interface of the node.
``publish``
    ``ephemeral`` publishes the container port on a host port docker picks, for
    a service addressed only through the compose network.
``count``
    Publish only the first ``count`` ports of a declared ``{start, end}`` range;
    a range that holds fewer is published whole.
``application_id``
    The application whose ``services.<service>.ports`` the term reads; omit to
    read the call's application. A stream relay publishes another
    application's port this way, as ``lookup('stream_relay_ports')`` returns.

A declared value that is a ``{start, end}`` mapping renders as ``start-end`` on
both sides, so a relay range needs no special term. In ``mode: host`` it renders
one block per port, because the long form of a stack file takes integers only.

In the effective swarm mode (``compose_mode_force`` or ``DEPLOYMENT_MODE``) a
``ports`` term that carries an ``ip`` and resolves ``ports.local`` is not
published: the routing mesh ignores the ip and would open the port on every
node. A TCP port listed in ``SWARM_ONION_HOST_BACKENDS`` (evaluated once, on the
stack host) is published in ``mode: host`` instead: the deploy pins its service
to the stack host, whose hidden service dials it from the host network, and
the swarm node baseline, loaded from the same list before the first stack
deploy of the run, drops every packet to it that does not arrive on ``lo``
until no service publishes it in host mode any more.
``expose``
feeds ``docker run -p``, which honours the ip, so it keeps such terms. A block
left without entries renders as an empty string.

``application_id`` is read from the play variables unless given as
``application_id=``. ``key='expose'`` names the block instead of ``ports``, for
Discourse's launcher file, whose ``expose:`` list is what becomes ``docker run
-p`` there.
"""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import trust_as_template

from utils.networks.lookup_context import resolve_var
from utils.roles.applications.config import get

_TERM_KEYS = frozenset(
    {
        "service",
        "protocol",
        "ip",
        "transport",
        "container",
        "mode",
        "publish",
        "count",
        "application_id",
    }
)
_TRANSPORTS = ("tcp", "udp")
_CONTAINER_SOURCES = ("internal", "same")
_MODES = ("ingress", "host")


def _as_str(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _rendered(value: Any) -> str:
    """A declared port value as compose writes it, ranges included."""
    if isinstance(value, Mapping):
        start, end = value.get("start"), value.get("end")
        if start is None or end is None:
            return ""
        return f"{_as_str(start)}-{_as_str(end)}"
    return _as_str(value)


def _count_of(value: Any) -> int | None:
    """The ``count`` key as a number, None when the term declares none."""
    if value is None:
        return None
    try:
        count = int(value)
    except (TypeError, ValueError):
        count = 0
    if count < 1:
        raise AnsibleError(
            f"container_ports: count must be a positive number, got {value!r}"
        )
    return count


def _single_ports(ports: str) -> list[int]:
    """Every port of a rendered ``port`` or ``start-end`` value, in order."""
    start, _, end = ports.partition("-")
    return list(range(int(start), int(end or start) + 1))


def _first_ports(ports: str, count: int | None) -> str:
    """
    Args:
        ports: a rendered ``port`` or ``start-end`` value.
        count: how many ports to keep from the start; None keeps all.
    """
    if count is None or "-" not in ports:
        return ports
    kept = _single_ports(ports)[:count]
    return f"{kept[0]}-{kept[-1]}" if len(kept) > 1 else str(kept[0])


def _transports_of(term: Mapping) -> list[str]:
    declared = term.get("transport")
    if declared is None:
        return [""]
    wanted = [declared] if isinstance(declared, str) else list(declared)
    for transport in wanted:
        if transport not in _TRANSPORTS:
            raise AnsibleError(
                f"container_ports: transport must be one of {_TRANSPORTS}, "
                f"got {transport!r}"
            )
    return wanted


def _normalised(term: Any) -> dict[str, Any]:
    """One term as a dict, accepting the legacy list form."""
    if isinstance(term, (list, tuple)):
        if len(term) not in (2, 3):
            raise AnsibleError(
                "container_ports: a list term must be [service_name, protocol] "
                f"or [service_name, protocol, host_ip], got {term!r}"
            )
        term = {
            "service": term[0],
            "protocol": term[1],
            **({"ip": term[2]} if len(term) == 3 else {}),
        }
    if not isinstance(term, Mapping):
        raise AnsibleError(
            f"container_ports: each term must be a list or a mapping, got {term!r}"
        )
    unknown = set(term) - _TERM_KEYS
    if unknown:
        raise AnsibleError(
            f"container_ports: unknown term key(s) {sorted(unknown)}; "
            f"valid keys are {sorted(_TERM_KEYS)}"
        )
    normalised = {
        "service": _as_str(term.get("service")),
        "protocol": _as_str(term.get("protocol")),
        "ip": _as_str(term.get("ip")),
        "transport": term.get("transport"),
        "container": _as_str(term.get("container")) or "internal",
        "mode": _as_str(term.get("mode")) or "ingress",
        "publish": _as_str(term.get("publish")),
        "count": _count_of(term.get("count")),
        "application_id": _as_str(term.get("application_id")),
    }
    if not normalised["service"] or not normalised["protocol"]:
        raise AnsibleError("container_ports: service and protocol must be non-empty")
    if normalised["container"] not in _CONTAINER_SOURCES:
        raise AnsibleError(
            f"container_ports: container must be one of {_CONTAINER_SOURCES}, "
            f"got {normalised['container']!r}"
        )
    if normalised["mode"] not in _MODES:
        raise AnsibleError(
            f"container_ports: mode must be one of {_MODES}, got {normalised['mode']!r}"
        )
    if normalised["publish"] and normalised["publish"] != "ephemeral":
        raise AnsibleError(
            "container_ports: publish accepts only 'ephemeral', "
            f"got {normalised['publish']!r}"
        )
    return normalised


def _short_line(term: Mapping, published: str, container: str, transport: str) -> str:
    suffix = f"/{transport}" if transport else ""
    if term["publish"] == "ephemeral":
        return f'  - "{container}{suffix}"'
    head = f"{term['ip']}:" if term["ip"] else ""
    return f'  - "{head}{published}:{container}{suffix}"'


def _onion_backend(backends: Any, owner: str, service: str, published: str) -> bool:
    """Whether a port is in the stack host's ``SWARM_ONION_HOST_BACKENDS``.

    Args:
        backends: the list as the play renders it; anything else is empty.
        owner: the application that owns the service.
        service: the service the term names.
        published: the ``ports.local`` port the term resolves.

    Returns:
        True when an ``{"application", "service", "port"}`` entry matches.
    """
    return isinstance(backends, list) and any(
        isinstance(entry, Mapping)
        and (entry.get("application"), entry.get("service"), _as_str(entry.get("port")))
        == (owner, service, published)
        for entry in backends
    )


def _host_lines(published: str, container: str, transport: str, ip: str) -> list[str]:
    lines: list[str] = []
    for host_port, target in zip(
        _single_ports(published), _single_ports(container), strict=True
    ):
        lines.extend(
            [
                f"  - target: {target}",
                f"    published: {host_port}",
                f"    protocol: {transport or 'tcp'}",
                "    mode: host",
                *([f"    host_ip: {ip}"] if ip else []),
            ]
        )
    return lines


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        if kwargs.get("ip"):
            raise AnsibleError(
                "container_ports: the 'ip=' keyword is removed; pass the host ip "
                "as the optional third element of each term, e.g. "
                "['gitea', 'http', DOCKER_BIND_HOST]"
            )
        if not terms:
            raise AnsibleError(
                "lookup('container_ports', [service_name, protocol[, host_ip]], ...) "
                "expects one or more terms"
            )
        parsed = [_normalised(term) for term in terms]

        templar = getattr(self, "_templar", None)
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        application_id = _as_str(
            kwargs.get("application_id") or variables.get("application_id")
        )
        if templar is not None and "{{" in application_id:
            with contextlib.suppress(Exception):
                application_id = _as_str(
                    templar.template(trust_as_template(application_id))
                )
        if not application_id:
            raise AnsibleError(
                "container_ports: no application_id in the play vars; pass "
                "application_id= explicitly"
            )

        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=getattr(self, "_templar", None)
        ).run([], variables=variables)[0]

        def _port(
            owner: str, service: str, scope: str, protocol: str, *, required: bool
        ) -> str:
            value = _rendered(
                get(
                    applications=applications,
                    application_id=owner,
                    config_path=f"services.{service}.ports.{scope}.{protocol}",
                    strict=False,
                    default="",
                )
            )
            if not value and required:
                raise AnsibleError(
                    f"container_ports: services.{service}.ports.{scope}.{protocol} "
                    f"is not set for '{owner}'"
                )
            return value

        block_key = _as_str(kwargs.get("key")) or "ports"
        if block_key not in ("ports", "expose"):
            raise AnsibleError(
                f"container_ports: key must be 'ports' or 'expose', got {block_key!r}"
            )
        effective_mode = _as_str(
            resolve_var(templar, variables.get("compose_mode_force", ""))
            or resolve_var(templar, variables.get("DEPLOYMENT_MODE", "compose"))
        )
        routing_mesh = block_key == "ports" and effective_mode == "swarm"
        onion_backends = (
            resolve_var(templar, variables.get("SWARM_ONION_HOST_BACKENDS"))
            if routing_mesh
            else []
        )
        lines = [f"{block_key}:"]
        for term in parsed:
            service, protocol = term["service"], term["protocol"]
            owner = term["application_id"] or application_id
            local = _port(owner, service, "local", protocol, required=False)
            mode = term["mode"]
            transports = _transports_of(term)
            if routing_mesh and term["ip"] and local:
                transports = [t for t in transports if t in ("", "tcp")]
                if not transports or not _onion_backend(
                    onion_backends, owner, service, local
                ):
                    continue
                mode = "host"
            published = local or _port(
                owner,
                service,
                "public",
                protocol,
                required=term["publish"] != "ephemeral",
            )
            published = _first_ports(published, term["count"])
            if term["container"] == "same":
                container = published
            else:
                container = _first_ports(
                    _port(owner, service, "internal", protocol, required=True),
                    term["count"],
                )
            for transport in transports:
                if mode == "host":
                    lines.extend(
                        _host_lines(
                            published,
                            container,
                            transport,
                            "" if routing_mesh else term["ip"],
                        )
                    )
                else:
                    lines.append(_short_line(term, published, container, transport))
        return ["\n".join(lines) if len(lines) > 1 else ""]
