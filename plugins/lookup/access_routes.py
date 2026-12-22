from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from plugins.lookup.access_classes import collect_classes
from utils.access.edge import edge_routes
from utils.access.routes import vhost_plan
from utils.access.variables import rendered


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        if not terms or len(terms) != 2:
            raise AnsibleError(
                "lookup('access_routes', application_id, vhost_key) expects 2 terms"
            )
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        application_id, vhost = terms
        routes = lookup_loader.get(
            "config", loader=self._loader, templar=self._templar
        ).run([application_id, "routes", {}], variables=variables)[0]
        any_classes = [
            name
            for name, geo in collect_classes(self, variables).items()
            if geo.admits_any
        ]
        return [
            vhost_plan(
                rendered(
                    self._templar,
                    edge_routes(variables, application_id, routes, self._templar),
                ),
                str(vhost or "") or None,
                any_classes,
                bool(kwargs.get("redirect", False)),
            )
        ]
