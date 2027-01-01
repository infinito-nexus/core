"""Lookup ``form_faults``: the managed forms of the deploy whose values do not work out.

    {{ lookup('form_faults', group_names) }}

Args:
    group_names: every group of the host, after the swarm auto-placement.

Returns:
    One ``<role> <form>: <reason>`` per form of ``meta/forms.yml`` of every role
    the deploy may run on the host, a record source the shared locks refuse among
    them; the reason names the field, never its value.
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.preflight.context import deploy_closure_context
from utils.roles.applications.converge import values
from utils.roles.applications.forms import SourceError, locks


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[list[str]]:
        if not terms or len(terms) != 1:
            raise AnsibleError(
                "lookup('form_faults', group_names) expects exactly 1 term"
            )
        try:
            context = deploy_closure_context(self, variables, terms[0])
        except (TypeError, ValueError) as exc:
            raise AnsibleError(f"form_faults: {exc}") from exc
        users = context.lookup("users")
        faults = []
        for role in context.roles:
            application = context.applications.get(role) or {}
            forms = application.get("forms") or {}
            for form in forms:
                try:
                    values(form, forms, application, users)
                    locks(role, {form: forms[form]}, application, users, {})
                except SourceError as exc:
                    faults.append(f"{role} {form}: {exc}")
        return [faults]
