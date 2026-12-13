from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.templating.vars import resolve_var

VARIABLE = "container_dns"


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        if terms:
            raise AnsibleError("service_resolvers lookup takes no term")
        templar = getattr(self, "_templar", None)
        vars_ = variables or getattr(templar, "available_variables", {}) or {}
        if VARIABLE not in vars_:
            raise AnsibleError(
                f"service_resolvers lookup: {VARIABLE} is not defined; "
                "group_vars/all defines it for every role"
            )
        resolvers = resolve_var(templar, vars_[VARIABLE])
        if not isinstance(resolvers, list) or not all(
            isinstance(resolver, str) and resolver for resolver in resolvers
        ):
            raise AnsibleError(
                f"service_resolvers lookup: {VARIABLE} must be a list of "
                f"addresses, got {resolvers!r}"
            )
        return list(resolvers)
