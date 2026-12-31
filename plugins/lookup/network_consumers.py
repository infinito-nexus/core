from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.networks.attachments import network_consumers
from utils.networks.lookup_context import build_context

if TYPE_CHECKING:
    from collections.abc import Sequence


class LookupModule(LookupBase):
    def run(
        self,
        terms: Sequence[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[list[str]]:
        """
        Args:
            terms: the role that shares its network.
            variables: the variables of the play.
            kwargs: none is known.

        Returns:
            The roles of the inventory that join it.
        """
        if not terms or len(terms) != 1 or kwargs:
            raise AnsibleError("network_consumers: expected exactly one role id")
        context = build_context(self, variables)
        return [
            network_consumers(
                context.registry,
                str(terms[0]),
                context.deployment_mode,
                context.roles,
                context.lookup_config,
                context.lookup_database,
            )
        ]
