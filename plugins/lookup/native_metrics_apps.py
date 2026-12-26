from __future__ import annotations

from typing import Any

from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.cache import ROLES_DIR
from utils.modes import COMPOSE, KUBERNETES, SWARM, require_arm
from utils.networks.metrics import serves_metrics
from utils.roles.applications.config import get as get_app_conf


class LookupModule(LookupBase):
    """
    Return a sorted list of deployed application IDs that satisfy all of:
      1. services.prometheus.native_metrics.enabled: true in their role config
      2. a prometheus.yml.j2 template at roles/<app_id>/templates/
      3. reachable from this prometheus: NOT on a node-local force_bridge
         network under swarm, which a swarm prometheus can neither join nor
         resolve, and NOT pinned to compose by its own compose_mode_force while
         the cluster runs swarm, which would make the scrape target name the
         wrong object. This is the single point that gates unreachable apps out
         of the native-metrics precreate + scrape.

    Used by web-app-prometheus/templates/configuration/prometheus.yml.j2 to auto-discover apps
    that expose a native /metrics endpoint without hardcoding each app name.

    Usage in a template:
      {% for app_id in lookup('native_metrics_apps') %}
      {% include 'roles/' + app_id + '/templates/prometheus.yml.j2' %}
      {% endfor %}

    'applications' is obtained via lookup('applications'), the merged-config SPOT.
    """

    def run(
        self,
        terms: list[Any],
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[list[str]]:
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}

        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=getattr(self, "_templar", None)
        ).run([], variables=vars_)[0]

        group_names: list[str] = vars_.get("group_names", [])
        deployment_mode = require_arm(
            self._templar.template(vars_["DEPLOYMENT_MODE"]),
            (COMPOSE, SWARM, KUBERNETES),
            "native_metrics_apps",
        )

        def config(role: str, path: str, default: Any) -> Any:
            return get_app_conf(
                applications=applications,
                application_id=role,
                config_path=path,
                strict=False,
                default=default,
                skip_missing_app=True,
            )

        return [
            [
                role
                for role in sorted(applications)
                if role in group_names
                and serves_metrics(role, deployment_mode, config, ROLES_DIR)
            ]
        ]
