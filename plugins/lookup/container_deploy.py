"""Lookup ``container_deploy``: emit the swarm ``deploy:`` head — the replica
count plus, for a role whose primary entity declares one, the placement
constraint. Renders the count alone on kubernetes, where no role is placed on a
swarm manager, and nothing in compose mode, so callers need no mode guard of
their own.

    {{ lookup('container_deploy') | indent(4) }}                # topology default
    {{ lookup('container_deploy', replicas=1) | indent(4) }}    # single-writer sidecar
    {{ lookup('container_deploy', replicas=n) | indent(4) }}    # explicit; '' = default
    {{ lookup('container_deploy', node=id) | indent(4) }}       # node-local data, in place of the role placement; '' = none

Callers that also need ``update_config``, ``restart_policy`` or ``resources``
append them under the same key.
"""

from __future__ import annotations

import contextlib
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from plugins.filter.swarm.placement import swarm_placement_rules
from utils.modes import COMPOSE, KUBERNETES, SWARM, require_arm
from utils.roles.meta_lookup import get_role_placement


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
        mode = require_arm(mode, (COMPOSE, SWARM, KUBERNETES), "container_deploy")
        if mode == COMPOSE:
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
        ).run(override, variables={**vars_, "DEPLOYMENT_MODE": mode})[0]

        lines = ["deploy:", f"  {replicas}"]
        if mode == KUBERNETES:
            return ["\n".join(lines)]
        placement = get_role_placement(str(application_id))
        constraints = []
        if kwargs.get("node"):
            constraints = [f"node.id == {kwargs['node']}"]
        elif placement:
            label = vars_.get("SWARM_NODE_LABEL_STACK_HOST", "")
            if templar is not None and label:
                label = templar.template(label)
            constraints = swarm_placement_rules(
                placement,
                (vars_.get("groups") or {}).get("svc-swarm-manager") or [],
                label,
            )
        if constraints:
            lines += ["  placement:", "    constraints:"]
            lines += [f"      - {constraint}" for constraint in constraints]
        return ["\n".join(lines)]
