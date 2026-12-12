from __future__ import annotations

import base64
import json
import re

_ESCAPED_UNIT = r'(?:\\u[0-9a-f]{4}|[\[\]{}":,])'
_ESCAPED_SUBSTRING = re.compile(
    rf"u?[0-9a-f]{{0,4}}{_ESCAPED_UNIT}*(?:\\(?:u[0-9a-f]{{0,3}})?)?"
)
_JSON_LINE_TERMINATORS = tuple(map(chr, (0x85, 0x2028, 0x2029)))
_DOTNET_TRIM = re.compile(r"^[^\S\x1c-\x1f]+|[^\S\x1c-\x1f]+$")
RECURRENCE_RULE = (
    "it is at most a few characters drawn from lowercase hex digits, 'u', "
    "'\\' and JSON punctuation, by itself or in a form the runner masks along "
    "with it (base64, JSON-escaped), so its mask can recur inside the "
    "\\u-escaped deploy matrix and the runner would drop that job output; "
    "use a longer value"
)


def escape(data: object) -> str:
    """
    Args:
        data: parsed JSON whose scalars are all strings.

    Returns:
        *data* as JSON with every string character written as a ``\\uXXXX``
        escape, so the text holds JSON punctuation, ``\\u`` and hex digits
        only.

    Raises:
        TypeError: a scalar is not a string.
    """
    if isinstance(data, str):
        units = data.encode("utf-16-be")
        return (
            '"'
            + "".join(
                f"\\u{units[index]:02x}{units[index + 1]:02x}"
                for index in range(0, len(units), 2)
            )
            + '"'
        )
    if isinstance(data, list):
        return "[" + ",".join(escape(item) for item in data) + "]"
    if isinstance(data, dict):
        return (
            "{"
            + ",".join(f"{escape(key)}:{escape(value)}" for key, value in data.items())
            + "}"
        )
    raise TypeError(f"a {type(data).__name__} has no escaped form")


def recurs_in_escaped(mask: str) -> bool:
    """
    Args:
        mask: a value the runner masks, from ``::add-mask::`` or a line of a
            secret.

    Returns:
        Whether *mask*, one of its trimmed lines the runner registers too, or
        a form the runner's secret masker adds for any of them (actions/runner
        ``ValueEncoders``), can occur inside :func:`escape` output.
    """
    return any(
        _ESCAPED_SUBSTRING.fullmatch(form)
        for value in _registered_values(mask)
        for form in _masked_forms(value)
        if form
    )


def _registered_values(mask: str) -> set[str]:
    values = {mask, mask.strip(), _DOTNET_TRIM.sub("", mask)}
    for line in re.split(r"[\r\n]", mask):
        values |= {line.strip(), _DOTNET_TRIM.sub("", line)}
    return values - {""}


def _powershell_post_ampersand(value: str) -> str:
    if "&+" in value:
        section = value[value.index("&+") + 3 :]
    elif "&" in value:
        section = value[value.rindex("&") + 1 :]
    else:
        return ""
    return section if len(section) >= 6 else ""


def _masked_forms(mask: str) -> set[str]:
    raw = mask.encode("utf-8")
    json_form = json.dumps(mask, ensure_ascii=False)[1:-1]
    for terminator in _JSON_LINE_TERMINATORS:
        json_form = json_form.replace(terminator, f"\\u{ord(terminator):04x}")
    forms = {mask, json_form, _powershell_post_ampersand(mask)}
    forms |= {
        base64.b64encode(raw[shift:] if len(raw) > shift else raw).decode("ascii")
        for shift in range(3)
    }
    if len(mask) > 8 and mask.startswith('"') and mask.endswith('"'):
        forms.add(mask[1:-1])
    return forms
