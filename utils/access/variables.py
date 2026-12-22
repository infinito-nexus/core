from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from utils.templating.ansible import _trust_as_template


def rendered(templar: Any, value: Any) -> Any:
    """
    Args:
        templar: the lookup's templar, or None outside a play.
        value: the variable as the play holds it.

    Returns:
        The variable with every embedded Jinja resolved.
    """
    if isinstance(value, Mapping):
        return {key: rendered(templar, item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [rendered(templar, item) for item in value]
    if isinstance(value, str) and "{{" in value and templar is not None:
        return templar.template(_trust_as_template(value))
    return value
