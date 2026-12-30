"""Lookup `db_instances`: the instance list of a central database engine.

    lookup('db_instances')                       # current application_id
    lookup('db_instances', 'svc-db-postgres')
    lookup('db_instances', 'svc-db-postgres', legacy_volume_host='mgr-01')
    lookup('db_instances', coordination_store_needed=true)   # bool
    lookup('db_instances', coordination_store=true)          # role id of the store
    lookup('db_instances', ha_engines=true)                  # [role id], sorted
    lookup('db_instances', primary_probes=true)              # [{"name", "src"}]
    lookup('db_instances', 'svc-db-openldap', exposure_conflicts=true)  # [str]
    lookup('db_instances', 'svc-db-postgres', founder=true)  # one instance
    lookup('db_instances', data_volume_candidates=true)      # [{"host", "volumes"}]
    lookup('db_instances', 'svc-db-postgres', data_conflicts=true)       # [str]
    lookup('db_instances', 'svc-db-postgres', render_conflicts=true)     # [str]
    lookup('db_instances', 'svc-db-postgres', migration_conflicts=true)  # [str]

An empty engine group falls back to the group its meta declares as
``ha.host_group``.

Returns ``{"form", "instances", "warnings", "ha"}`` from
``utils.roles.db.instances.build_instances``; warnings are also displayed.
The fact ``DB_HA_VOLUMES_WITH_DATA`` (inventory host to its volumes that hold
data) decides which instance keeps the standalone volume and which one is the
founder (``utils.roles.db.volumes``).
"""

from __future__ import annotations

import contextlib
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.utils.display import Display

from plugins.lookup.tor_reachable import is_reachable
from utils.modes import COMPOSE, KUBERNETES, SWARM, require_arm
from utils.roles.db.instances import (
    DbInstancesError,
    coordination_store,
    coordination_store_needed,
    engine_model,
    ha_engines,
    ha_exposure_conflicts,
    primary_probes,
)
from utils.roles.db.volumes import (
    data_conflicts,
    data_volume_candidates,
    founder,
    migration_conflicts,
    render_conflicts,
)

display = Display()


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[dict]:
        terms = terms or []
        if len(terms) > 1:
            raise AnsibleError(
                "db_instances: expected at most 1 term, the engine application_id"
            )
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        templar = getattr(self, "_templar", None)

        def _templated(value):
            if templar is not None:
                with contextlib.suppress(Exception):
                    return templar.template(value)
            return value

        app_id = str(_templated(terms[0] if terms else vars_.get("application_id")))
        mode = str(_templated(vars_.get("DEPLOYMENT_MODE", "compose"))).strip()
        groups = vars_.get("groups", {}) or {}
        held = _templated(vars_.get("DB_HA_VOLUMES_WITH_DATA")) or {}
        try:
            if kwargs.get("data_volume_candidates"):
                return [data_volume_candidates(groups, mode)]
            if kwargs.get("render_conflicts"):
                return [render_conflicts(app_id, groups, mode, held)]
            if kwargs.get("data_conflicts") or kwargs.get("migration_conflicts"):
                conflicts = (
                    data_conflicts
                    if kwargs.get("data_conflicts")
                    else migration_conflicts
                )
                stack_host = str(_templated(vars_.get("STACK_HOST")))
                return [conflicts(app_id, groups, mode, held, stack_host)]
            if kwargs.get("coordination_store"):
                return [coordination_store()]
            if kwargs.get("ha_engines"):
                return [sorted(ha_engines())]
            if kwargs.get("primary_probes"):
                return [primary_probes()]
            if kwargs.get("exposure_conflicts"):
                applications = lookup_loader.get(
                    "applications",
                    loader=getattr(self, "_loader", None),
                    templar=templar,
                ).run([], variables=vars_)[0]
                return [
                    ha_exposure_conflicts(
                        app_id,
                        applications.get(app_id) or {},
                        tor_reachable=is_reachable(applications, app_id),
                    )
                ]
        except DbInstancesError as exc:
            raise AnsibleError(str(exc)) from exc
        mode = require_arm(
            _templated(vars_.get("DEPLOYMENT_MODE", "compose")),
            (COMPOSE, SWARM, KUBERNETES),
            "db_instances",
        )
        groups = vars_.get("groups", {}) or {}
        try:
            if kwargs.get("coordination_store_needed"):
                return [coordination_store_needed(groups, mode)]
            result = engine_model(
                app_id,
                groups,
                mode,
                legacy_volume_host=kwargs.get("legacy_volume_host"),
                held=held,
            )
        except DbInstancesError as exc:
            raise AnsibleError(str(exc)) from exc
        if kwargs.get("founder"):
            return [founder(result)]
        for warning in result["warnings"]:
            display.warning(warning)
        return [result]
