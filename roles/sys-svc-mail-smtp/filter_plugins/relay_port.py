"""Filters that find what docker keeps on the port of the local SMTP relay."""

from __future__ import annotations

import shlex
from typing import Any

from ansible.errors import AnsibleFilterError

from utils.preflight.ports import DOCKER_PROCESSES, parse_listeners

RELAY_PORT = 25
RELAY_ADDRESSES = frozenset({"*", "0.0.0.0", "127.0.0.1", "[::]", "[::1]"})  # noqa: S104 - compared with ss output, nothing binds
SWARM_HOLDER = (
    "The port belongs to a swarm service. On a swarm manager, find its stack with "
    "'docker service ls' and stop it with: docker stack rm <stack>"
)


def relay_port_docker_addresses(ss_output: str) -> list[str]:
    """The addresses of the relay's port that docker itself listens on.

    Args:
        ss_output: the stdout of ``ss -Htlnpu``.

    Returns:
        Every ``address:port`` that keeps postfix off the loopback. A port
        docker publishes on another address of the host only is left out,
        because postfix binds next to it.
    """
    try:
        listeners = parse_listeners(str(ss_output))
    except ValueError as exc:
        raise AnsibleFilterError(f"relay_port_docker_addresses: {exc}") from exc
    return sorted(
        {
            f"{listener.address}:{listener.port}"
            for listener in listeners
            if listener.protocol == "tcp"
            and listener.port == RELAY_PORT
            and listener.address in RELAY_ADDRESSES
            and any(name in DOCKER_PROCESSES for name, _pid in listener.processes)
        }
    )


def relay_port_holders(ps_output: str, compose: str) -> list[str]:
    """Every container on the relay's port with the command that stops it.

    Args:
        ps_output: one ``name<TAB>compose working dir<TAB>swarm stack`` line per
            container; a label the container lacks is empty.
        compose: the path of the compose wrapper.

    Returns:
        One sentence per container that ends with the command. No command in it
        removes a volume. Without a container the port belongs to the routing
        mesh, so the sentence names a swarm service.
    """
    holders = []
    for line in str(ps_output).splitlines():
        if not line.strip():
            continue
        try:
            name, instance, stack = line.split("\t")
        except ValueError as exc:
            raise AnsibleFilterError(
                f"relay_port_holders: unparsable line {line!r}"
            ) from exc
        if instance:
            stop = f"{compose} --chdir {shlex.quote(instance)} down"
        elif stack:
            stop = f"docker stack rm {shlex.quote(stack)}"
        else:
            container = shlex.quote(name)
            stop = (
                f"container update --restart=no {container} "
                f"&& container stop {container}"
            )
        holders.append(f"The port belongs to container {name}. Stop it with: {stop}")
    return holders or [SWARM_HOLDER]


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "relay_port_docker_addresses": relay_port_docker_addresses,
            "relay_port_holders": relay_port_holders,
        }
