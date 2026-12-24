"""Lookup ``proxy_pass``: thin wrapper emitting the mode-aware directive via
:func:`utils.networks.proxy.resolve_upstream` + :func:`render_proxy_pass`.

``stream=True`` emits the directive of an nginx ``stream`` server through
:func:`render_stream_proxy_pass` instead; ``tail`` belongs to HTTP and is
refused there.

Trip-wire: a role's ``compose_mode_force`` stays in scope while its vhost
renders locations of other apps (the ``/logout`` location of web-svc-logout),
so the override applies only when the term names the scope's own
``application_id``."""

from __future__ import annotations

import contextlib
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.modes import COMPOSE, KUBERNETES, SWARM, require_arm
from utils.networks.proxy import (
    render_proxy_pass,
    render_stream_proxy_pass,
    resolve_upstream,
    resolve_upstream_scheme,
)
from utils.roles.applications.config import get as get_app_conf
from utils.templating.ansible import _trust_as_template


def _as_str(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _as_bool(value: Any) -> bool:
    return _as_str(value).lower() in ("true", "1", "yes")


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        if not terms:
            raise AnsibleError("proxy_pass lookup requires the application_id term")

        application_id = _as_str(terms[0])
        if not application_id:
            raise AnsibleError("proxy_pass: application_id must be non-empty")

        service_key = _as_str(terms[1]) if len(terms) > 1 else ""
        port_kind = _as_str(terms[2]) if len(terms) > 2 else "http"
        if not port_kind:
            port_kind = "http"
        stream = _as_bool(kwargs.get("stream"))
        if stream and "tail" in kwargs:
            raise AnsibleError(
                "proxy_pass: stream=True takes no tail; it shapes an HTTP request URI"
            )
        tail = _as_str(kwargs.get("tail")) or "request"

        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        templar = getattr(self, "_templar", None)

        raw_mode = vars_.get("DEPLOYMENT_MODE", "compose")
        if templar is not None:
            with contextlib.suppress(Exception):
                raw_mode = templar.template(raw_mode)
        real_deployment_mode = str(raw_mode).strip()

        mode_force = vars_.get("compose_mode_force", "")
        scope_application_id = vars_.get("application_id", "")
        if templar is not None:
            with contextlib.suppress(Exception):
                mode_force = templar.template(mode_force)
            with contextlib.suppress(Exception):
                scope_application_id = templar.template(scope_application_id)
        scope_application_id = _as_str(scope_application_id)
        if scope_application_id and scope_application_id != application_id:
            mode_force = ""
        deployment_mode = require_arm(
            _as_str(mode_force) or real_deployment_mode,
            (COMPOSE, SWARM, KUBERNETES),
            "proxy_pass",
        )
        if real_deployment_mode == KUBERNETES and deployment_mode != KUBERNETES:
            raise AnsibleError(
                f"proxy_pass: {application_id!r} forces {deployment_mode}, and the "
                "proxy inside the cluster reaches no container outside of it"
            )

        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=getattr(self, "_templar", None)
        ).run([], variables=vars_)[0]

        force_bridge_raw = get_app_conf(
            applications=applications,
            application_id=application_id,
            config_path="networks.local.force_bridge",
            strict=False,
            default=False,
            skip_missing_app=True,
        )
        if templar is not None and isinstance(force_bridge_raw, str):
            with contextlib.suppress(Exception):
                force_bridge_raw = templar.template(
                    _trust_as_template(force_bridge_raw)
                )
        if isinstance(force_bridge_raw, str) and "{{" in force_bridge_raw:
            raise AnsibleError(
                f"proxy_pass: networks.local.force_bridge for "
                f"{application_id!r} did not template: {force_bridge_raw!r}"
            )
        host_gateway = _as_bool(force_bridge_raw) and real_deployment_mode == "swarm"

        try:
            authority = resolve_upstream(
                applications,
                application_id,
                service_key,
                port_kind,
                deployment_mode,
                local_port=_as_str(kwargs.get("local_port")),
                internal_port=_as_str(kwargs.get("internal_port")),
                host_gateway=host_gateway,
            )
            if stream:
                return [
                    render_stream_proxy_pass(authority, deployment_mode, host_gateway)
                ]
            return [
                render_proxy_pass(
                    authority,
                    deployment_mode,
                    tail=tail,
                    host_gateway=host_gateway,
                    scheme=resolve_upstream_scheme(
                        applications, application_id, service_key
                    ),
                )
            ]
        except ValueError as exc:
            raise AnsibleError(f"proxy_pass: {exc}") from exc
