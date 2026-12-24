from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.networks.reachability import NETWORKS, network_of
from utils.templating.vars import resolve_var

if TYPE_CHECKING:
    from collections.abc import Callable


def networks_served(ask: Callable[..., Any], roles: list[str]) -> set[str]:
    """
    Args:
        ask: answers a lookup by name and terms with its first result.
        roles: the role whose networks are asked for, empty for the node.
    """
    if not roles:
        return {name for name in NETWORKS if ask("network_served", name)}
    siblings = ask("network_siblings", ask("domain", roles[0]))
    return {network_of(sibling) for sibling in siblings}


class LookupModule(LookupBase):
    """
    Args:
        role_id: optional, asks for the networks of this role only.

    Returns:
        The networks this node serves besides the one of the canonical
        ``web-svc-logout`` domain, in registry order. ``[]`` when the inventory
        brings its own issuer (``OIDC_OVERRIDE.URL``), whose answers this node
        never sees.
    """

    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        if len(terms) > 1:
            raise AnsibleError("lookup('logout_networks', role_id) expects one role")
        templar = getattr(self, "_templar", None)
        variables = variables or getattr(templar, "available_variables", {}) or {}

        def ask(name: str, *args: str) -> Any:
            return lookup_loader.get(name, loader=self._loader, templar=templar).run(
                list(args), variables=variables
            )[0]

        if "URL" in (resolve_var(templar, variables.get("OIDC_OVERRIDE")) or {}):
            return [[]]
        served = networks_served(ask, terms)
        served.discard(network_of(ask("domain", "web-svc-logout")))
        return [[name for name in NETWORKS if name in served]]
