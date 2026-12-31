from __future__ import annotations

from pathlib import Path
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.design.branding import asset_urls, resolve_branding
from utils.design.companions import companion_roles, companions
from utils.design.cosmos import FLAVOR_FULL, cosmos_flavor, cosmos_provider
from utils.roles.applications.services.registry import (
    build_service_registry_from_roles_dir,
)
from utils.tls.aligned import RenderedPage
from utils.tls.common import as_str, require, vhost_domain

ASSET_DIR = "design"


class LookupModule(LookupBase):
    """
    lookup('design', application_id)

    Returns the resolved corporate branding of one role:
      logo   absolute logo path, or False when the replacement is disabled
      title  title text, or False when the replacement is disabled
      name   role README H1
      label  title, else name (for installers that require a site name)
      slots  {name: {width, height, text_only, frame}}
      domain canonical domain of the role
      dest   CDN directory the generated assets are written to
      urls   {"favicon_ico": url, "<slot>": {"png": url, "svg": url}}
      relative_urls  the same tree as host-relative URLs every vhost serves
      cosmos the role drawing the cosmos sky behind this role, or ""
      cosmos_flavor  the sky's flavor (full or colors), or "" without a provider
      cosmos_sheet   whether the role's templates/cosmos.css.j2 applies: the
                     flavor is full
      companions     {key: {role, origin}} of the libraries that stand behind
                     this role together with the sky (horizon, weather) and
                     answer the vhost being rendered, or {}
    """

    def _sub(self, name: str, terms: list, variables: dict[str, Any]) -> Any:
        plugin = lookup_loader.get(
            name,
            loader=getattr(self, "_loader", None),
            templar=getattr(self, "_templar", None),
        )
        return plugin.run(terms, variables=variables)[0]

    def _companions(
        self,
        applications: dict[str, Any],
        application_id: str,
        registry: dict[str, Any],
        variables: dict[str, Any],
    ) -> dict[str, dict[str, str]]:
        if not companion_roles(applications, application_id, registry):
            return {}
        templar = getattr(self, "_templar", None)
        primary = require(variables, "DOMAIN_PRIMARY", str)
        page = RenderedPage(
            applications=applications,
            domains=self._sub("domains", [], variables),
            application_id=application_id,
            protocol="https"
            if require(variables, "TLS_ENABLED", (bool, int))
            else "http",
            vhost=vhost_domain(variables, templar),
        )
        return companions(
            page,
            registry,
            as_str(templar.template(primary) if templar else primary),
        )

    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        variables = variables or {}
        if len(terms) != 1:
            raise AnsibleError("design: expects exactly one application_id")
        application_id = str(terms[0]).strip()
        root = variables.get("playbook_dir")
        if not root:
            raise AnsibleError("design: 'playbook_dir' is unavailable")

        applications = self._sub("applications", [], variables)
        registry = build_service_registry_from_roles_dir(Path(str(root)) / "roles")
        try:
            branding = resolve_branding(applications, application_id, Path(str(root)))
            flavor = cosmos_flavor(applications, application_id, registry)
        except (KeyError, ValueError) as exc:
            raise AnsibleError(f"design: {exc}") from exc

        cdn = self._sub("cdn", [application_id], variables)
        base_url = f"{cdn['urls']['role']['release']['img'].rstrip('/')}/{ASSET_DIR}"
        relative_base = (
            f"{cdn['relative_urls']['role']['release']['img'].rstrip('/')}/{ASSET_DIR}"
        )

        return [
            {
                **branding,
                "domain": self._sub("domain", [application_id], variables),
                "dest": str(Path(cdn["role"]["release"]["img"]) / ASSET_DIR),
                "urls": asset_urls(base_url, branding["slots"]),
                "relative_urls": asset_urls(relative_base, branding["slots"]),
                "cosmos": cosmos_provider(applications, application_id, registry),
                "cosmos_flavor": flavor,
                "cosmos_sheet": flavor == FLAVOR_FULL,
                "companions": self._companions(
                    applications, application_id, registry, variables
                ),
            }
        ]
