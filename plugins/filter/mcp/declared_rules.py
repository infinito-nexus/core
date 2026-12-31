"""Filter ``mcp_declared_rules``: the egress rules every role in a cluster is given."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.kubernetes.policy import entry_rule
from utils.networks.proxy import REVERSE_PROXY_APPLICATION_ID

if TYPE_CHECKING:
    from collections.abc import Mapping


def mcp_declared_rules(dns_rule: Mapping[str, Any]) -> list[dict[str, Any]]:
    """
    Args:
        dns_rule: who answers for names, as one egress rule.

    Returns:
        The rule of the name service and the rule of the entry point, as the
        policies of a role carry them.
    """
    return [dict(dns_rule), entry_rule(REVERSE_PROXY_APPLICATION_ID)]


class FilterModule:
    def filters(self):
        return {"mcp_declared_rules": mcp_declared_rules}
