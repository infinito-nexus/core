from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase


class LookupModule(LookupBase):
    """Container names (``services.<key>.name``) of every service whose declared
    ``backup.<marker>`` equals the wanted boolean.

    Args:
        terms: exactly two, the backup marker key (e.g. ``database_routine`` or
            ``stop_required``) and the boolean the marker must equal. A service
            that does not declare the marker never matches.
        variables: the play variables; the live merged ``applications`` config
            is read through them.

    Returns:
        One list: the sorted, de-duplicated container names.
    """

    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[list[str]]:
        if not terms or len(terms) != 2 or not isinstance(terms[1], bool):
            raise AnsibleError(
                "backup_containers requires the backup marker key and the boolean it must equal"
            )
        marker, wanted = terms
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}

        applications = lookup_loader.get(
            "applications",
            loader=self._loader,
            templar=getattr(self, "_templar", None),
        ).run([], variables=vars_)[0]

        names: set[str] = set()
        if isinstance(applications, Mapping):
            for app in applications.values():
                services = app.get("services") if isinstance(app, Mapping) else None
                if not isinstance(services, Mapping):
                    continue
                for svc in services.values():
                    backup = svc.get("backup") if isinstance(svc, Mapping) else None
                    if not isinstance(backup, Mapping) or marker not in backup:
                        continue
                    if bool(backup[marker]) is wanted and svc.get("name"):
                        names.add(svc["name"])
        return [sorted(names)]
