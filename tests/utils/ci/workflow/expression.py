from __future__ import annotations

import json
import math
import operator
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

STATUS_FUNCTIONS = ("always", "cancelled", "failure", "success")

_WRAPPED = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)
_TOKEN = re.compile(
    r"""\s*(?:
        (?P<text>'(?:[^']|'')*')
      | (?P<number>\d+(?:\.\d+)?)
      | (?P<name>[A-Za-z_][\w-]*)
      | (?P<symbol>&&|\|\||==|!=|<=|>=|[<>!().,*])
    )""",
    re.VERBOSE,
)
_CONSTANTS = {"true": True, "false": False, "null": None}
_ORDER = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "==": operator.eq,
    "!=": operator.ne,
}


def _tokens(text: str) -> list[tuple[str, str]]:
    found = []
    position = 0
    source = text.rstrip()
    while position < len(source):
        match = _TOKEN.match(source, position)
        if match is None:
            raise ValueError(f"cannot read {source[position:]!r} in {text!r}")
        found.append((str(match.lastgroup), match[str(match.lastgroup)]))
        position = match.end()
    return found


def _number(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, bool | int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value) if value.strip() else 0.0
        except ValueError:
            return math.nan
    return math.nan


def _comparable(left: Any, right: Any) -> tuple[Any, Any]:
    if isinstance(left, str) and isinstance(right, str):
        return left.casefold(), right.casefold()
    return _number(left), _number(right)


def _contains(haystack: Any, needle: Any) -> bool:
    if isinstance(haystack, list):
        return any(operator.eq(*_comparable(item, needle)) for item in haystack)
    return str(needle).casefold() in str(haystack or "").casefold()


def _starts_with(text: Any, start: Any) -> bool:
    return str(text or "").casefold().startswith(str(start).casefold())


def _written(value: Any) -> str:
    if value is None:
        return ""
    return str(value).lower() if isinstance(value, bool) else str(value)


def _format(text: str, *values: Any) -> str:
    return text.format(*map(_written, values))


def truthy(value: Any) -> bool:
    """
    Args:
        value: what a condition evaluates to.

    Returns:
        Whether it lets its job or step run.
    """
    if isinstance(value, float) and math.isnan(value):
        return False
    return value is not None and value not in (False, "", 0)


class _Parser:
    def __init__(
        self,
        text: str,
        context: Mapping[str, Any],
        functions: Mapping[str, Callable[..., Any]],
    ) -> None:
        self.tokens = _tokens(text)
        self.context = context
        self.functions = functions

    def _next_is(self, *symbols: str) -> bool:
        return bool(self.tokens) and self.tokens[0] in {
            ("symbol", symbol) for symbol in symbols
        }

    def _take(self, symbol: str) -> None:
        if not self._next_is(symbol):
            raise ValueError(f"expected {symbol!r} before {self.tokens}")
        self.tokens.pop(0)

    def whole(self) -> Any:
        value = self._either()
        if self.tokens:
            raise ValueError(f"unread rest {self.tokens}")
        return value

    def _either(self) -> Any:
        value = self._both()
        while self._next_is("||"):
            self._take("||")
            other = self._both()
            value = value if truthy(value) else other
        return value

    def _both(self) -> Any:
        value = self._compared(("==", "!="), self._ordered)
        while self._next_is("&&"):
            self._take("&&")
            other = self._compared(("==", "!="), self._ordered)
            value = other if truthy(value) else value
        return value

    def _ordered(self) -> Any:
        return self._compared(("<", "<=", ">", ">="), self._negated)

    def _compared(self, symbols: tuple[str, ...], operand: Callable[[], Any]) -> Any:
        value = operand()
        while self._next_is(*symbols):
            symbol = self.tokens.pop(0)[1]
            value = _ORDER[symbol](*_comparable(value, operand()))
        return value

    def _negated(self) -> Any:
        if self._next_is("!"):
            self._take("!")
            return not truthy(self._negated())
        return self._value()

    def _value(self) -> Any:
        if self._next_is("("):
            self._take("(")
            value = self._either()
            self._take(")")
            return value
        if not self.tokens:
            raise ValueError("the expression ends where a value belongs")
        kind, token = self.tokens.pop(0)
        if kind == "text":
            return token[1:-1].replace("''", "'")
        if kind == "number":
            return float(token) if "." in token else int(token)
        if kind != "name":
            raise ValueError(f"no value starts with {token!r}")
        if self._next_is("("):
            return self._call(token)
        if token in _CONSTANTS:
            return _CONSTANTS[token]
        return self._lookup(self.context[token])

    def _call(self, name: str) -> Any:
        self._take("(")
        arguments = []
        while not self._next_is(")"):
            arguments.append(self._either())
            if self._next_is(","):
                self._take(",")
        self._take(")")
        return self.functions[name](*arguments)

    def _lookup(self, value: Any) -> Any:
        while self._next_is("."):
            self._take(".")
            if self._next_is("*"):
                self._take("*")
                value = _Each(value.values())
                continue
            key = self.tokens.pop(0)[1]
            if isinstance(value, _Each):
                value = _Each(item[key] for item in value if key in item)
            else:
                value = (value or {}).get(key)
        return value


class _Each(list):
    pass


def evaluate(
    text: str,
    context: Mapping[str, Any],
    status: Mapping[str, Callable[[], bool]] | None = None,
) -> Any:
    """
    Args:
        text: one expression, with or without its ``${{ }}``.
        context: the contexts it may name (``inputs``, ``needs``, ...); a
            context that is missing raises ``KeyError``, a key inside one is
            null like on GitHub.
        status: the status functions of :data:`STATUS_FUNCTIONS` it may call.

    Returns:
        The value of the expression.

    Raises:
        ValueError: the expression does not parse, or ``fromJSON`` reads text
            that is no JSON.
    """
    wrapped = _WRAPPED.fullmatch(text.strip())
    functions = {
        "contains": _contains,
        "format": _format,
        "fromJSON": json.loads,
        "startsWith": _starts_with,
        **(status or {}),
    }
    return _Parser(wrapped[1] if wrapped else text, context, functions).whole()


def render(text: str, context: Mapping[str, Any]) -> str:
    """
    Args:
        text: a value of a workflow that may hold ``${{ }}`` parts.
        context: the contexts those parts may name.

    Returns:
        The text with every part replaced by its value, written like GitHub
        writes it: null empty, booleans in lower case.
    """
    return _WRAPPED.sub(lambda match: _written(evaluate(match[1], context)), text)
