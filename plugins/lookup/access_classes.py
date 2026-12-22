from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.access.classes import AccessError, Geo, resolve, validate_classes
from utils.access.edge import edge_variables
from utils.access.variables import rendered


def as_dict(classification: Geo) -> dict[str, Any]:
    """
    Args:
        classification: one resolved class.

    Returns:
        ``{any, default, allowed, admitted, onion}`` as plain data for Jinja.
    """
    return {
        "any": classification.admits_any,
        "default": classification.default,
        "allowed": list(classification.allowed),
        "admitted": classification.admitted(),
        "onion": classification.onion,
    }


def collect_sources_and_classes(
    lookup: LookupBase, variables: dict[str, Any]
) -> tuple[dict[str, list[str]], dict[str, Geo]]:
    """
    Args:
        lookup: the calling lookup, for its loader and templar.
        variables: the variables in scope.
    """
    templar = getattr(lookup, "_templar", None)
    loader = getattr(lookup, "_loader", None)
    sources_lookup = lookup_loader.get("access_sources", loader=loader, templar=templar)
    sources = sources_lookup.run([], variables=variables)[0]
    raw = rendered(templar, edge_variables(variables, templar).get("ACCESS_CLASSES"))
    try:
        return sources, resolve(validate_classes(raw, sources), sources)
    except AccessError as exc:
        raise AnsibleError(f"access_classes: {exc}") from exc


def collect_classes(lookup: LookupBase, variables: dict[str, Any]) -> dict[str, Geo]:
    """
    Args:
        lookup: the calling lookup, for its loader and templar.
        variables: the variables in scope.
    """
    return collect_sources_and_classes(lookup, variables)[1]


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        if terms:
            raise AnsibleError("lookup('access_classes') takes no terms")
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        classes = collect_classes(self, variables)
        return [{name: as_dict(geo) for name, geo in classes.items()}]
