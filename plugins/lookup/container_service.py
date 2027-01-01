"""Lookup `container_service`: swarm-style service name for queries.

Sibling of `container_address` for service-level commands. While
`container_address` resolves to a runtime container ID for
`docker exec`, this lookup returns the addressable form for
`container service ps`, `container service logs`, and
`container ps --filter "label=com.docker.swarm.service.name=..."`.

Returns a string safe to embed unchanged into a shell command:

* Compose mode  - the bare service-key (e.g. `matomo`). Compose tracks
  services by container_name; the bare key matches `container ps -f
  name=matomo` and is the only useful form on a compose host.
* Swarm mode    - `<stack>_<service_key>`, matching how Docker Swarm
  names every service and how `container service ps` accepts them.
  The stack name is derived from ``application_id`` via the
  ``entity_name`` filter, mirroring how ``docker stack deploy``
  composes the stack name in
  ``sys-svc-compose/handlers/main.yml``.
* Kubernetes mode - `<service>.<role>.svc`, the name of the Service in
  front of the pods. As the Swarm name does, it serves as the host of a
  URL and as the target of `container service update --force`. The
  cluster has no `service ps`, `service logs` or service label.

Both terms (application_id, service_key) are required.
``services.<service_key>.name`` must exist in the resolved application
config.
"""

from __future__ import annotations

import contextlib
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.modes import COMPOSE, KUBERNETES, SWARM, require_arm
from utils.roles.entity.name import entity_name
from utils.roles.pod import in_pods, pod_host, service_of


def _as_str(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _resolve_bare_name(
    applications: dict[str, Any], application_id: str, service_key: str
) -> str:
    app = applications.get(application_id)
    if not isinstance(app, dict):
        raise AnsibleError(
            f"container_service: unknown application_id '{application_id}'"
        )
    services = app.get("services") or {}
    if not isinstance(services, dict):
        raise AnsibleError(
            f"container_service: '{application_id}' has no services dict"
        )
    entry = services.get(service_key)
    if not isinstance(entry, dict) and service_key == "application":
        entity = entity_name(application_id)
        if entity:
            entry = services.get(entity)
    if not isinstance(entry, dict):
        raise AnsibleError(
            f"container_service: service '{service_key}' missing in "
            f"'{application_id}' services config"
        )
    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        raise AnsibleError(
            f"container_service: services.{service_key}.name not set for "
            f"'{application_id}'"
        )
    return name.strip()


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        if not terms or len(terms) != 2:
            raise AnsibleError(
                "container_service lookup requires exactly two terms: "
                "application_id and service_key"
            )

        application_id = _as_str(terms[0])
        service_key = _as_str(terms[1])
        if not application_id:
            raise AnsibleError(
                "container_service: application_id must be a non-empty string"
            )
        if not service_key:
            raise AnsibleError(
                "container_service: service_key must be a non-empty string"
            )

        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        templar = getattr(self, "_templar", None)

        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=getattr(self, "_templar", None)
        ).run([], variables=vars_)[0]

        bare_name = _resolve_bare_name(applications, application_id, service_key)

        raw_mode = vars_.get("DEPLOYMENT_MODE", "compose")
        if templar is not None:
            with contextlib.suppress(Exception):
                raw_mode = templar.template(raw_mode)
        deployment_mode = require_arm(
            raw_mode, (COMPOSE, SWARM, KUBERNETES), "container_service"
        )

        if in_pods(vars_, templar, application_id):
            services = applications[application_id]["services"]
            service = service_of(application_id, service_key, services)
            try:
                return [pod_host(application_id, service)]
            except ValueError as exc:
                raise AnsibleError(f"container_service: {exc}") from exc

        if deployment_mode != "swarm":
            return [bare_name]

        stack_name = entity_name(application_id)
        if not stack_name:
            raise AnsibleError(
                f"container_service: cannot derive stack name from "
                f"application_id '{application_id}'"
            )

        return [f"{stack_name}_{service_key}"]
