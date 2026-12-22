from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from typing import Any

PRIORITIES = {"raw": -300, "filter": 0, "dstnat": -100, "srcnat": 100}
TERMINAL = ("accept", "drop", "masquerade", "dnat")
_TOKEN = re.compile(r'"[^"]*"|[{}]|,|!=|[^\s{},]+')


@dataclass(frozen=True)
class Packet:
    iif: str = ""
    oif: str = ""
    saddr: str = ""
    daddr: str = ""
    proto: str = "tcp"
    dport: int = 0
    family: str = "ipv4"
    direction: str = "original"
    state: str = "new"
    dnat: bool = False
    original_dport: int | None = None


def _unquote(token: str) -> str:
    return token.strip('"')


def _element(set_type: str, text: str) -> Any:
    if set_type == "ipv4_addr":
        return ipaddress.ip_network(text, strict=False)
    if set_type == "inet_service":
        return int(text)
    if set_type == "ifname":
        return _unquote(text)
    if set_type == "ipv4_addr . inet_proto . inet_service":
        address, proto, port = text.split(" . ")
        return (ipaddress.ip_address(address), proto, int(port))
    raise ValueError(f"unknown set type {set_type!r} for {text!r}")


class Ruleset:
    def __init__(self, text: str) -> None:
        self.sets: dict[str, tuple[str, list[Any]]] = {}
        self.chains: dict[str, tuple[int, list[list[str]]]] = {}
        lines = [line.strip() for line in text.splitlines()]
        index = 0
        while index < len(lines):
            line = lines[index]
            match = re.fullmatch(r"(set|chain) (\w+) \{", line)
            index += 1
            if not match:
                continue
            body = []
            while lines[index] != "}":
                if lines[index]:
                    body.append(lines[index])
                index += 1
            if match[1] == "set":
                self._set(match[2], body)
            else:
                self._chain(match[2], body)

    def _set(self, name: str, body: list[str]) -> None:
        set_type = next(line[5:] for line in body if line.startswith("type "))
        elements = []
        for line in body:
            if line.startswith("elements = {"):
                inner = line[len("elements = {") : line.rindex("}")]
                elements = [
                    _element(set_type, item.strip())
                    for item in inner.split(",")
                    if item.strip()
                ]
        self.sets[name] = (set_type, elements)

    def _chain(self, name: str, body: list[str]) -> None:
        hook = re.fullmatch(
            r"type \w+ hook \w+ priority ([^;]+); policy accept;", body[0]
        )
        if hook is None:
            raise ValueError(f"chain {name} has no hook line: {body[0]!r}")
        words = hook[1].split()
        priority = PRIORITIES[words[0]]
        if len(words) == 3:
            priority += int(words[2]) * (1 if words[1] == "+" else -1)
        self.chains[name] = (priority, [_TOKEN.findall(rule) for rule in body[1:]])

    def priority(self, chain: str) -> int:
        return self.chains[chain][0]

    def verdict(self, chain: str, packet: Packet) -> tuple[str, ...] | None:
        for tokens in self.chains[chain][1]:
            outcome = self._rule(tokens, packet)
            if outcome is not None:
                return outcome
        return None

    def dropped(self, chain: str, packet: Packet) -> bool:
        return self.verdict(chain, packet) == ("drop",)

    def _rule(self, tokens: list[str], packet: Packet) -> tuple[str, ...] | None:
        index = 0
        while index < len(tokens):
            token = tokens[index]
            if token in TERMINAL:
                return tuple(tokens[index:])
            selectors, index = self._selectors(tokens, index)
            negated = tokens[index] == "!="
            if negated:
                index += 1
            value, index = self._value(tokens, index)
            observed = [selector(packet) for selector in selectors]
            if any(item is None for item in observed):
                return None
            if self._matches(observed, value) == negated:
                return None
        raise ValueError(f"rule without a verdict: {' '.join(tokens)}")

    def _selectors(self, tokens: list[str], index: int) -> tuple[list[Any], int]:
        selectors = []
        while True:
            selector, index = self._selector(tokens, index)
            selectors.append(selector)
            if tokens[index] != ".":
                return selectors, index
            index += 1

    @staticmethod
    def _selector(tokens: list[str], index: int) -> tuple[Any, int]:
        pair = (tokens[index], tokens[index + 1])

        def ipv4(field: str) -> Any:
            return lambda p: (
                ipaddress.ip_address(getattr(p, field)) if p.family == "ipv4" else None
            )

        known = {
            ("ip", "saddr"): ipv4("saddr"),
            ("ip", "daddr"): ipv4("daddr"),
            ("meta", "l4proto"): lambda p: p.proto,
            ("meta", "nfproto"): lambda p: p.family,
            ("th", "dport"): lambda p: p.dport,
            ("ct", "direction"): lambda p: p.direction,
            ("ct", "state"): lambda p: p.state,
            ("ct", "status"): lambda p: "dnat" if p.dnat else "",
        }
        if pair in known:
            return known[pair], index + 2
        if pair[0] in ("tcp", "udp") and pair[1] == "dport":
            proto = pair[0]
            return (lambda p: p.dport if p.proto == proto else -1), index + 2
        if pair[0] in ("iifname", "oifname"):
            field = "iif" if pair[0] == "iifname" else "oif"
            return (lambda p: getattr(p, field)), index + 1
        if tokens[index : index + 3] == ["ct", "original", "proto-dst"]:
            return (
                lambda p: p.dport if p.original_dport is None else p.original_dport
            ), index + 3
        raise ValueError(f"unknown expression at {' '.join(tokens[index:])}")

    def _value(self, tokens: list[str], index: int) -> tuple[Any, int]:
        token = tokens[index]
        if token.startswith("@"):
            return ("set", self.sets[token[1:]][1]), index + 1
        if token == "{":
            end = tokens.index("}", index)
            items = [_unquote(item) for item in tokens[index + 1 : end] if item != ","]
            return ("group", items), end + 1
        return ("literal", _unquote(token)), index + 1

    @staticmethod
    def _matches(observed: list[Any], value: tuple[str, Any]) -> bool:
        kind, expected = value
        if kind == "set":
            return any(_member(observed, element) for element in expected)
        if kind == "group":
            return any(_member(observed, item) for item in expected)
        return _member(observed, expected)


def _member(observed: list[Any], element: Any) -> bool:
    if len(observed) > 1:
        return all(
            _member([item], part) for item, part in zip(observed, element, strict=True)
        )
    (item,) = observed
    if isinstance(item, (ipaddress.IPv4Address, ipaddress.IPv6Address)):
        if isinstance(element, (ipaddress.IPv4Network, ipaddress.IPv6Network)):
            return item in element
        return item in ipaddress.ip_network(str(element), strict=False)
    if isinstance(item, int):
        return item == int(element)
    return item == element
