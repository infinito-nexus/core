# STRICT TLS resolver (without SAN/cert identity planning).
#
# Certificate identity planning (SAN list, cert/key paths) is moved to:
#   lookup_plugins/cert.py

from __future__ import annotations

from functools import partial
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.cache.base import _render_with_templar
from utils.domains.served import served_owners
from utils.tls.common import (
    AVAILABLE_FLAVORS,
    align_domain_to_consumer,
    as_str,
    collect_domains_for_app,
    norm_domain,
    redirect_targets,
    require,
    resolve_enabled,
    resolve_mode,
    resolve_term,
    uniq_preserve,
    want_get,
)
from utils.tls.overrides import with_rendered_tls


class LookupModule(LookupBase):
    def run(self, terms, variables: dict | None = None, **kwargs):
        variables = variables or {}

        if not terms or len(terms) not in (1, 2):
            raise AnsibleError(
                "tls: one or two terms required: (domain|application_id[, want_path])"
            )

        templar = getattr(self, "_templar", None)
        term = as_str(templar.template(terms[0]) if templar else terms[0])
        if not term:
            raise AnsibleError("tls: term is empty")

        want = as_str(terms[1]).strip() if len(terms) == 2 else ""

        domains = lookup_loader.get(
            "domains", loader=self._loader, templar=getattr(self, "_templar", None)
        ).run([], variables=variables)[0]
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=getattr(self, "_templar", None)
        ).run([], variables=variables, lazy=True)[0]
        enabled_default = require(variables, "TLS_ENABLED", (bool, int))
        mode_default = as_str(require(variables, "TLS_MODE", str))

        if mode_default not in AVAILABLE_FLAVORS:
            raise AnsibleError(
                f"tls: TLS_MODE must be one of {sorted(AVAILABLE_FLAVORS)}, got '{mode_default}'"
            )

        forced_mode = as_str(kwargs.get("mode", "auto")).lower()
        consumer = as_str(kwargs.get("consumer", ""))

        app_id, primary_domain = resolve_term(
            term,
            domains=domains,
            applications=applications,
            redirects=redirect_targets(variables),
            served=served_owners(variables),
            forced_mode=forced_mode,
            err_prefix="tls",
        )

        if forced_mode == "app" or (forced_mode == "auto" and "." not in term):
            primary_domain = norm_domain(
                align_domain_to_consumer(
                    domains,
                    app_id,
                    primary_domain,
                    consumer=consumer,
                    variables=variables,
                    templar=templar,
                )
            )

        all_domains = collect_domains_for_app(domains, app_id, err_prefix="tls")
        all_domains = (
            uniq_preserve([primary_domain, *all_domains])
            if all_domains
            else [primary_domain]
        )

        app = applications.get(app_id, {})
        if not isinstance(app, dict):
            app = {}
        app = with_rendered_tls(
            app,
            partial(
                _render_with_templar,
                templar=templar,
                variables=variables,
                raw_applications=applications,
            ),
            where=f"tls: '{app_id}'",
        )

        enabled = resolve_enabled(
            app, bool(enabled_default), primary_domain=primary_domain
        )
        mode = resolve_mode(app, enabled, mode_default, err_prefix="tls")

        if mode not in {"off"} | AVAILABLE_FLAVORS:
            raise AnsibleError(f"tls: unsupported mode '{mode}' for app '{app_id}'")

        web_protocol = "https" if enabled else "http"
        websocket_protocol = "wss" if enabled else "ws"
        web_port = 443 if enabled else 80
        origin = f"{web_protocol}://{primary_domain}"
        base_url = f"{origin}/"

        resolved: dict[str, Any] = {
            "application_id": app_id,
            "domain": primary_domain,
            "enabled": enabled,
            "mode": mode,
            "domains": {"primary": primary_domain, "all": all_domains},
            "protocols": {"web": web_protocol, "websocket": websocket_protocol},
            "ports": {"web": web_port},
            "url": {"base": base_url, "origin": origin},
        }

        if want:
            return [want_get(resolved, want)]
        return [resolved]
