from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from plugins.lookup.access_classes import collect_sources_and_classes
from utils.access.classes import PUBLIC, admits
from utils.access.edge import edge_routes
from utils.access.routes import route_class
from utils.access.variables import rendered


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        if not terms or len(terms) != 3:
            raise AnsibleError(
                "lookup('access_admits', application_id, route, source) expects 3 terms"
            )
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        application_id, route, source = (str(term) for term in terms)
        routes = lookup_loader.get(
            "config", loader=self._loader, templar=self._templar
        ).run([application_id, "routes", {}], variables=variables)[0]
        try:
            klass = route_class(
                rendered(
                    self._templar,
                    edge_routes(variables, application_id, routes, self._templar),
                ),
                route,
            )
        except KeyError as exc:
            raise AnsibleError(f"access_admits: {application_id}: {exc}") from exc
        sources, classes = collect_sources_and_classes(self, variables)
        if source not in sources:
            raise AnsibleError(f"access_admits: unknown source {source!r}")
        if klass not in classes:
            raise AnsibleError(
                f"access_admits: {application_id}: route {route!r} names unknown "
                f"class {klass!r}"
            )
        return [
            admits(classes[PUBLIC], source, sources)
            and admits(classes[klass], source, sources)
        ]
