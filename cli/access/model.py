from __future__ import annotations

import copy
from dataclasses import dataclass, field

from utils.access.edge import CLASSES_KEY, DEFAULTS_FILE
from utils.cache.yaml import load_yaml_any

EDGE_GROUP = "svc-prx-openresty"


class AccessRefusedError(ValueError):
    pass


@dataclass
class AccessState:
    """
    Args:
        sources: ``ACCESS_SOURCES``, a name mapped to its CIDRs.
        classes: ``ACCESS_CLASSES``, a class mapped to its source names.
        routes: role mapped to route name mapped to its class override.
        ports: role mapped to service mapped to port key mapped to its class
            override.
        inherited_applications: the edge hosts whose ``applications`` another
            inventory level decides while their host_vars hold none.
    """

    sources: dict[str, list[str]] = field(default_factory=dict)
    classes: dict[str, list[str]] = field(default_factory=dict)
    routes: dict[str, dict[str, str]] = field(default_factory=dict)
    ports: dict[str, dict[str, dict[str, str]]] = field(default_factory=dict)
    inherited_applications: tuple[str, ...] = ()

    def copy(self) -> AccessState:
        return copy.deepcopy(self)


def default_classes() -> dict[str, list[str]]:
    return {
        name: list(members)
        for name, members in load_yaml_any(str(DEFAULTS_FILE))[CLASSES_KEY].items()
    }
