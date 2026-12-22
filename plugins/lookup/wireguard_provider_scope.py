from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.networks.wireguard_provider import (
    APPLICATION_ID,
    NO_CONTRACT,
    container_contract,
)


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        if not terms or len(terms) != 1:
            raise AnsibleError(
                "lookup('wireguard_provider_scope', <role id>) expects one role id."
            )
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        group_names = list(variables.get("group_names") or [])
        if APPLICATION_ID not in group_names:
            return [dict(NO_CONTRACT)]
        own = lookup_loader.get(
            "applications",
            loader=getattr(self, "_loader", None),
            templar=getattr(self, "_templar", None),
        ).run([APPLICATION_ID, {}], variables=variables)[0]
        try:
            return [container_contract({APPLICATION_ID: own}, group_names, terms[0])]
        except (ValueError, TypeError) as exc:
            raise AnsibleError(str(exc)) from exc
