"""The part of the Common Expression Language the admission policies of the
roles are written in. What it does not know it refuses."""

from __future__ import annotations

import operator
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

    Part = Callable[[dict[str, Any]], Any]

TOKEN = re.compile(r"\s*('[^']*'|\"[^\"]*\"|\d+|\w+|\.\?|&&|==|<=|[!+.,()\[\]])")
ABSENT = object()
WORDS = {"true": True, "false": False}
RELATIONS = {
    "==": lambda left, right: type(left) is type(right) and left == right,
    "<=": operator.le,
    "in": lambda left, right: left in right,
}


class CelError(ValueError):
    pass


@dataclass(frozen=True)
class Maybe:
    value: Any


def _field(value: Any, name: str, optional: bool) -> Any:
    if isinstance(value, Maybe):
        value, optional = value.value, True
    found = value.get(name, ABSENT) if isinstance(value, dict) else ABSENT
    if optional:
        return Maybe(found)
    if found is ABSENT:
        raise CelError(f"no such field: {name}")
    return found


@dataclass(frozen=True)
class Selection:
    """
    Args:
        parent: what the field is asked of.
        name: the field.
    """

    parent: Part
    name: str

    def __call__(self, scope: dict[str, Any]) -> Any:
        return _field(self.parent(scope), self.name, False)


def _truth(value: Any) -> bool:
    if not isinstance(value, bool):
        raise CelError(f"{value!r} is neither true nor false")
    return value


class _Reader:
    def __init__(self, text: str) -> None:
        self.tokens: list[str] = []
        at = 0
        while at < len(text.rstrip()):
            match = TOKEN.match(text, at)
            if match is None:
                raise CelError(f"cannot read {text[at:]!r}")
            self.tokens.append(match[1])
            at = match.end()

    def take(self, *wanted: str) -> str | None:
        if self.tokens and self.tokens[0] in wanted:
            return self.tokens.pop(0)
        return None

    def expect(self, token: str) -> None:
        if self.take(token) is None:
            raise CelError(f"{token!r} is missing before {self.tokens[:1]}")

    def listed(self, end: str) -> list[Part]:
        parts: list[Part] = []
        while self.take(end) is None:
            if parts:
                self.expect(",")
            parts.append(self.conjunction())
        return parts

    def conjunction(self) -> Part:
        parts = [self.relation()]
        while self.take("&&"):
            parts.append(self.relation())
        if len(parts) == 1:
            return parts[0]
        return lambda scope: all(_truth(part(scope)) for part in parts)

    def relation(self) -> Part:
        left = self.total()
        sign = self.take(*RELATIONS)
        if sign is None:
            return left
        right = self.total()
        return lambda scope: RELATIONS[sign](left(scope), right(scope))

    def total(self) -> Part:
        parts = [self.negation()]
        while self.take("+"):
            parts.append(self.negation())
        if len(parts) == 1:
            return parts[0]
        return lambda scope: [each for part in parts for each in part(scope)]

    def negation(self) -> Part:
        if self.take("!"):
            inner = self.negation()
            return lambda scope: not _truth(inner(scope))
        return self.member()

    def member(self) -> Part:
        value = self.primary()
        while sign := self.take(".", ".?"):
            value = self.selected(value, self.tokens.pop(0), sign == ".?")
        return value

    def selected(self, value: Part, name: str, optional: bool) -> Part:
        if optional:
            return lambda scope: _field(value(scope), name, True)
        if not self.take("("):
            return Selection(value, name)
        if name == "orValue":
            (other,) = self.listed(")")

            def either(scope: dict[str, Any]) -> Any:
                found = value(scope).value
                return other(scope) if found is ABSENT else found

            return either
        if name == "all":
            each = self.tokens.pop(0)
            self.expect(",")
            (rule,) = self.listed(")")
            return lambda scope: all(
                _truth(rule({**scope, each: item})) for item in value(scope)
            )
        raise CelError(f"no such function: {name}")

    def primary(self) -> Part:
        token = self.tokens.pop(0)
        if token == "(":
            inner = self.conjunction()
            self.expect(")")
            return inner
        if token == "[":
            parts = self.listed("]")
            return lambda scope: [part(scope) for part in parts]
        if token[0] in "'\"":
            return lambda _scope: token[1:-1]
        if token.isdigit():
            return lambda _scope: int(token)
        if token in WORDS:
            return lambda _scope: WORDS[token]
        if token == "has" and self.take("("):
            (asked,) = self.listed(")")
            if not isinstance(asked, Selection):
                raise CelError("has() asks for a field")
            return lambda scope: _has(asked, scope)
        return lambda scope: _field(scope, token, False)


def _has(asked: Selection, scope: dict[str, Any]) -> bool:
    return _field(asked.parent(scope), asked.name, True).value is not ABSENT


def evaluate(expression: str, scope: dict[str, Any]) -> Any:
    """
    Args:
        expression: what a policy says.
        scope: the values it knows, by their names.

    Returns:
        What the expression comes to.

    Raises:
        CelError: it cannot be read, or it asks for a field that is not there.
    """
    reader = _Reader(expression)
    value = reader.conjunction()
    if reader.tokens:
        raise CelError(f"cannot read {reader.tokens}")
    return value(scope)


def refusals(policy: dict[str, Any], known: dict[str, Any]) -> list[str]:
    """
    Args:
        policy: a ValidatingAdmissionPolicy.
        known: what its rules may read, as ``object`` and ``request``.

    Returns:
        The message of every rule that refuses it; a rule that cannot be
        evaluated refuses as well.
    """
    scope = dict(known)
    scope["variables"] = {
        entry["name"]: evaluate(entry["expression"], scope)
        for entry in policy["spec"].get("variables", [])
    }

    def allows(rule: dict[str, Any]) -> bool:
        try:
            return _truth(evaluate(rule["expression"], scope))
        except CelError:
            return False

    return [
        rule["message"] for rule in policy["spec"]["validations"] if not allows(rule)
    ]
