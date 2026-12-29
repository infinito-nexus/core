from __future__ import annotations

import re
from ipaddress import ip_address
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

_SET = re.compile(r"set (\w+) \{[^{}]*elements = \{([^{}]*)\}\s*\}")
_CHAIN = re.compile(r"chain \w+ \{([^{}]*)\}")
_HOOK = re.compile(r"type filter hook (\w+) priority (-?\d+); policy accept;")
_DOCKER_REWRITES_AT = -100
_MATCH = re.compile(
    r"(iifname|meta nfproto|fib daddr type|tcp dport|ip saddr|ip6 saddr)"
    r' (!= )?(?:"([^"]+)"|(\S+)) '
)


def sets_of(ruleset: str) -> dict[str, list[str]]:
    """
    Args:
        ruleset: the text ``nft -f`` loads.

    Returns:
        The elements of every set.
    """
    return {
        name: [element.strip() for element in elements.split(",")]
        for name, elements in _SET.findall(ruleset)
    }


def _drops(rule: str, packet: Mapping[str, str], sets: dict[str, list[str]]) -> bool:
    hit, rest = True, rule
    while found := _MATCH.match(rest):
        field, negated, quoted, plain = found.groups()
        value = quoted or plain
        wanted = sets[value[1:]] if value.startswith("@") else [value]
        held = packet.get(field)
        hit = hit and held is not None and (held in wanted) != bool(negated)
        rest = rest[found.end() :]
    if rest != "drop":
        raise ValueError(f"no verdict is known for {rest!r} in {rule!r}")
    return hit


def _rules_on_arrival(ruleset: str) -> list[str]:
    """
    Args:
        ruleset: the text ``nft -f`` loads.

    Returns:
        The rules that see a connection while it still carries the published port,
        before Docker rewrites it to the address and the port of a container.
    """
    rules = []
    for chain in _CHAIN.findall(ruleset):
        first, *rest = [line.strip() for line in chain.splitlines() if line.strip()]
        if not (hooked := _HOOK.fullmatch(first)):
            raise ValueError(f"no hook is known for {first!r}")
        hook, priority = hooked.groups()
        if hook == "prerouting" and int(priority) < _DOCKER_REWRITES_AT:
            rules += rest
    return rules


def passes(ruleset: str, source: str, port: int, interface: str = "eth0") -> bool:
    """
    Args:
        ruleset: the text ``nft -f`` loads: sets of single addresses, and chains
            that accept what none of their rules drops. A chain that starts at
            another hook or after Docker's rewrite stops nothing.
        source: the address a TCP connection to this host comes from.
        port: the port it is for.
        interface: where it comes in.

    Returns:
        Whether it reaches the port.

    Raises:
        ValueError: a line of a chain is none this module can judge.
    """
    family = f"ipv{ip_address(source).version}"
    packet = {
        "iifname": interface,
        "meta nfproto": family,
        "fib daddr type": "local",
        "tcp dport": str(port),
        "ip saddr" if family == "ipv4" else "ip6 saddr": source,
    }
    sets = sets_of(ruleset)
    dropped = [_drops(rule, packet, sets) for rule in _rules_on_arrival(ruleset)]
    return True not in dropped
