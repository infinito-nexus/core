"""Lookup `container_host`: the name one container reaches another one by.

Thin wrapper around :func:`utils.networks.proxy.container_host`. For every
file of a role that names a second container, above all an nginx that passes
to a variable: its ``resolver`` knows no search domains.

Terms:
    application_id: the role the container belongs to, not always the caller.
    service_key: the key of the service in the compose file of that role.

Returns:
    * Compose and Swarm mode - the service key, which Docker answers.
    * Kubernetes mode - the full name of the Service.

Examples::

    set $upstream http://{{ lookup('container_host', application_id, 'front') }};
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.networks.kubernetes import cluster_domain
from utils.networks.proxy import container_host
from utils.templating.vars import resolve_var


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        if not terms or len(terms) != 2:
            raise AnsibleError(
                "container_host lookup requires exactly two terms: "
                "application_id and service_key"
            )
        templar = getattr(self, "_templar", None)
        vars_ = variables or getattr(templar, "available_variables", {}) or {}
        mode = str(resolve_var(templar, vars_.get("DEPLOYMENT_MODE", "compose")))
        domain = cluster_domain(templar, vars_, mode)
        try:
            return [container_host(str(terms[0]), str(terms[1]), mode, domain)]
        except ValueError as exc:
            raise AnsibleError(f"container_host: {exc}") from exc
