from __future__ import annotations

import json
import re
from typing import Any

_TAG = re.compile(r"\{\{([#/]?)([^{}]+)\}\}")


def _seen(scopes: list[Any], path: str) -> Any:
    for scope in reversed(scopes):
        value = scope
        for part in path.split("."):
            if isinstance(value, list) and part.isdigit() and int(part) < len(value):
                value = value[int(part)]
            elif isinstance(value, dict) and part in value:
                value = value[part]
            else:
                break
        else:
            return value
    return ""


def rendered(template: str, *scopes: Any) -> str:
    """
    Args:
        template: a message the indexer sends.
        scopes: what it knows, the innermost last.

    Returns:
        What the indexer makes of it: a section once per element of a list, a
        value as JSON would hold it between quotes.
    """
    held, made, position = list(scopes), [], 0
    while found := _TAG.search(template, position):
        made.append(template[position : found.start()])
        kind, path = found.groups()
        position = found.end()
        if not kind:
            made.append(json.dumps(str(_seen(held, path)))[1:-1])
            continue
        close = template.index(f"{{{{/{path}}}}}", position)
        body = template[position:close]
        value = _seen(held, path)
        made += [rendered(body, *held, one) for one in value or ()]
        position = close + len(f"{{{{/{path}}}}}")
    return "".join([*made, template[position:]])
