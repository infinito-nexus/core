"""Lookup ``container_deploy``: emit the swarm ``deploy:`` head — the replica
count plus the placement constraints: the placement of the primary entity of a
role that declares one, and, in a cluster with sandbox nodes, the side of the
sandbox the role belongs to. Renders nothing outside swarm mode, so callers
need no mode guard of their own.

    {{ lookup('container_deploy') | indent(4) }}                # topology default
    {{ lookup('container_deploy', replicas=1) | indent(4) }}    # single-writer sidecar
    {{ lookup('container_deploy', replicas=n) | indent(4) }}    # explicit; '' = default
    {{ lookup('container_deploy', node=id) | indent(4) }}       # node-local data, in place of every other constraint; '' = no node holds any

Without ``node`` the caller does not know where the data of the service lies.
The sandbox constraint is then left out while its volumes stay on their node,
because it could move the service away from them.

Callers that also need ``update_config``, ``restart_policy`` or ``resources``
append them under the same key.
"""

from __future__ import annotations

import contextlib
from typing import Any

from ansible.errors import AnsibleError
from ansible.module_utils.parsing.convert_bool import boolean
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.roles.meta_lookup import get_role_placement
from utils.storage.nfs import swarm_nfs_backed

SANDBOX_ROLE = "svc-virt-kata"


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        if terms:
            raise AnsibleError(
                "container_deploy lookup takes no positional terms; "
                "pass the replica count as replicas=<n>"
            )

        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        templar = getattr(self, "_templar", None)

        mode = (
            vars_.get("compose_mode")
            or vars_.get("compose_mode_force")
            or vars_.get("DEPLOYMENT_MODE", "compose")
        )
        if templar is not None:
            with contextlib.suppress(Exception):
                mode = templar.template(mode)
        if str(mode).strip() != "swarm":
            return [""]

        application_id = vars_.get("application_id")
        if templar is not None and application_id is not None:
            with contextlib.suppress(Exception):
                application_id = templar.template(application_id)
        if not application_id:
            raise AnsibleError(
                "container_deploy lookup: application_id is required in variables"
            )

        replicas_override = kwargs.get("replicas", "")
        override = [replicas_override] if str(replicas_override) != "" else []
        replicas = lookup_loader.get(
            "compose_replicas", loader=self._loader, templar=templar
        ).run(override, variables={**vars_, "DEPLOYMENT_MODE": "swarm"})[0]

        lines = ["deploy:", f"  {replicas}"]
        if kwargs.get("node"):
            constraints = [f"node.id == {kwargs['node']}"]
        else:
            placement = get_role_placement(str(application_id))
            constraints = [f"node.role == {placement}"] if placement else []
            constraints += self._sandbox_constraint(
                str(application_id), vars_, templar, "node" in kwargs
            )
        if constraints:
            lines += ["  placement:", "    constraints:"]
            lines += [f"      - {constraint}" for constraint in constraints]
        return ["\n".join(lines)]

    def _sandbox_constraint(
        self,
        application_id: str,
        vars_: dict[str, Any],
        templar: Any,
        located: bool,
    ) -> list[str]:
        """
        Args:
            application_id: the role the service belongs to.
            vars_: the play variables.
            templar: the templar of the lookup, or None.
            located: whether the caller knows where the data of the service lies.

        Returns:
            The constraint ``roles/sys-svc-container/templates/deploy.yml.j2``
            gives every other service of the role, none in a cluster without
            sandbox nodes and none for data on a node nobody named.
        """
        if SANDBOX_ROLE not in vars_["groups"]:
            return []
        backend = vars_["storage"]["backend"]
        if templar is not None:
            backend = templar.template(backend)
        if not located and not swarm_nfs_backed(
            {},
            application_id=application_id,
            deployment_mode="swarm",
            storage_backend=backend,
        ):
            return []
        sandboxed = lookup_loader.get(
            "config", loader=self._loader, templar=templar
        ).run([application_id, "services.kata.enabled", False], variables=vars_)[0]
        operator = "==" if boolean(sandboxed) else "!="
        return [f"node.labels.{vars_['SANDBOX_NODE_LABEL']} {operator} true"]
