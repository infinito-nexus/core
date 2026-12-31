from __future__ import annotations

import re

ROW = re.compile(r'^\s*(?:"([^"]*)"|default)\s+"?([^";]*)"?;$', re.MULTILINE)
VARIABLE = re.compile(r"\$\{?(\w+)\}?")


def _matched(source: str, value: str, subject: str) -> str | None:
    """Return the value of one regular expression row, ``None`` without a match.

    Args:
        source: the row's source, starting with ``~`` or ``~*``.
        value: the row's value, which may name groups of the source.
        subject: the value of the block's source variable.
    """
    caseless = source.startswith("~*")
    match = re.search(
        source[2:] if caseless else source[1:],
        subject,
        re.IGNORECASE if caseless else 0,
    )
    if match is None:
        return None
    return VARIABLE.sub(lambda name: match[name[1]] or "", value)


def mapped(rendered: str, variable: str, subject: str) -> str:
    """Return the value nginx gives ``variable`` for ``subject``.

    Args:
        rendered: the rendered config holding the ``map`` block.
        variable: the mapped variable without ``$``.
        subject: the value of the block's source variable.

    Returns:
        The value of the row equal to ``subject`` without regard to case, else
        of the first matching regular expression, else the default, else ``""``.

    Raises:
        AssertionError: no block maps ``variable``.
    """
    block = re.search(
        rf"map \$\w+ \${variable} \{{\n(.*?)\n\s*\}}\n", rendered, re.DOTALL
    )
    if block is None:
        raise AssertionError(f"no map for ${variable}")
    rows = ROW.findall(block[1])
    plain = {source: value for source, value in rows if not source.startswith("~")}
    if subject and subject.lower() in plain:
        return plain[subject.lower()]
    values = (
        _matched(source, value, subject)
        for source, value in rows
        if source.startswith("~")
    )
    return next((value for value in values if value is not None), plain.get("", ""))
