"""Lookup `compose_only`: emit a `key: "<value>"` YAML pair everywhere but
in swarm mode, which refuses it.

Kubernetes mode emits it too: the render backend translates, ignores or
refuses each key by name, so a setting such as `runtime`, which isolates a
container, never disappears unseen.

A single SPOT for every service-level YAML key that is structurally
incompatible with `docker stack deploy` and must therefore be omitted
when IS_SWARM_MODE. Currently used for:

* `container_name` — swarm rejects it alongside `deploy.replicas > 1`
  ("can't set container_name and X as container name must be unique").
* `pull_policy` — swarm rejects it as "Additional property pull_policy
  is not allowed" (compose-only extension).

Both call sites look identical:

    {{ lookup('compose_only', 'container_name', MY_CONTAINER) }}
    {{ lookup('compose_only', 'pull_policy', 'never') }}

The value is always double-quoted in the output. That makes the emit
safe for YAML edge cases like `restart: no` (bare `no` would otherwise
parse as a boolean) without burdening the caller with quoting rules.
"""

from __future__ import annotations

import contextlib
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.modes import COMPOSE, KUBERNETES, SWARM, require_arm


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        if not terms or len(terms) != 2:
            raise AnsibleError(
                "compose_only lookup requires exactly two terms: the key and the value"
            )
        key = str(terms[0]).strip()
        value = str(terms[1])
        if not key:
            raise AnsibleError("compose_only lookup: key term must be non-empty")

        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        raw_mode = vars_.get("DEPLOYMENT_MODE", "compose")
        templar = getattr(self, "_templar", None)
        if templar is not None:
            with contextlib.suppress(Exception):
                raw_mode = templar.template(raw_mode)

        mode_force = vars_.get("compose_mode_force", "")
        if templar is not None:
            with contextlib.suppress(Exception):
                mode_force = templar.template(mode_force)
        effective_mode = require_arm(
            mode_force or raw_mode, (COMPOSE, SWARM, KUBERNETES), "compose_only"
        )

        if effective_mode == SWARM and not bool(kwargs.get("node_local", False)):
            return [""]
        return [f'{key}: "{value}"']
