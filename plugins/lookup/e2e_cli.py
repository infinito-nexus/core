"""Lookup ``e2e_cli``: the CLI test role and whether this play runs it.

    "{{ lookup('e2e_cli') }}"
    -> {"role": "test-e2e-cli", "runs": true}

The destructor stage includes the role when ``runs`` holds, and the MCP
adapters admit it as a client under the same condition.
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.roles.e2e_cli import E2E_CLI_ROLE, e2e_cli_runs


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        if terms:
            raise AnsibleError("e2e_cli: expected no terms, lookup('e2e_cli')")
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        templar = getattr(self, "_templar", None)
        runtime = vars_.get("RUNTIME")
        if templar is not None and isinstance(runtime, str) and "{{" in runtime:
            runtime = templar.template(runtime)
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=templar
        ).run([], variables=vars_)[0]
        services_by_role = {
            role_id: config.get("services")
            for role_id, config in applications.items()
            if isinstance(config, dict)
        }
        return [
            {
                "role": E2E_CLI_ROLE,
                "runs": e2e_cli_runs(services_by_role, runtime),
            }
        ]
