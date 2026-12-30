"""Lookup ``media_networks``: the media networks the compose file of
``application_id`` references as ``external: true``.

Usage:

    {{ lookup('media_networks') }}

Returns one dict per media network ``compose_networks`` emits: ``name`` (e.g.
``coturn-media``) and its pinned ``subnet``.
The swarm deploy handler pre-creates them, so whichever of the provider and its
consumers deploys first finds the network present.
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.networks.lookup_context import build_context, resolve_var
from utils.networks.media_net import media_networks


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        if terms:
            raise AnsibleError("media_networks lookup takes no positional terms")

        ctx = build_context(self, variables, honour_mode_force=False)

        application_id = resolve_var(ctx.templar, ctx.vars.get("application_id"))
        if not application_id:
            raise AnsibleError(
                "media_networks lookup: application_id is required in variables"
            )

        try:
            return [
                media_networks(
                    application_id=str(application_id),
                    deployment_mode=ctx.deployment_mode,
                    registry=ctx.registry,
                    lookup_config=ctx.lookup_config,
                    lookup_database=ctx.lookup_database,
                )
            ]
        except ValueError as exc:
            raise AnsibleError(f"media_networks: {exc}") from exc
