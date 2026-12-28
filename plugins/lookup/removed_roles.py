"""Lookup ``removed_roles``: what to tell a host that names a role that is gone.

    {{ lookup('removed_roles') }}

Returns one string: a message per removed role that the groups or the
``applications`` of this host still name, empty when there is none. It reads
the inventory unrendered, so it works before the first task of a deploy and
does not depend on ``VALIDATE``.
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils import PROJECT_ROOT
from utils.cache.base import _resolve_override_mapping
from utils.roles.removed import (
    REMOVED_ROLES,
    removed_role_entries,
    removed_role_message,
)


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        if terms or kwargs:
            raise AnsibleError("removed_roles: takes no arguments")
        templar = self._templar
        vars_ = variables or templar.available_variables
        if "group_names" not in vars_:
            raise AnsibleError(
                "removed_roles: required variable 'group_names' is not set"
            )
        applications = _resolve_override_mapping(vars_, "applications", templar=templar)
        messages = []
        for role in REMOVED_ROLES:
            entries = removed_role_entries(
                role, vars_["group_names"], applications, PROJECT_ROOT / "roles"
            )
            if entries:
                messages.append(removed_role_message(role, entries))
        return ["\n\n".join(messages)]
