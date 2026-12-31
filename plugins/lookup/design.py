from __future__ import annotations

from pathlib import Path
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.design.branding import asset_urls, resolve_branding
from utils.design.cosmos import (
    DESIGN_PROVIDER,
    FLAVOR_FULL,
    cosmos_flavor,
    cosmos_provider,
)
from utils.roles.applications.services.registry import (
    build_service_registry_from_roles_dir,
)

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
    """

    def _sub(
        self, name: str, terms: list, variables: dict[str, Any], **kwargs: Any
    ) -> Any:
        plugin = lookup_loader.get(
            name,
            loader=getattr(self, "_loader", None),
            templar=getattr(self, "_templar", None),
        )
        return plugin.run(terms, variables=variables, **kwargs)[0]

    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        variables = variables or {}
        if len(terms) != 1:
            raise AnsibleError("design: expects exactly one application_id")
        application_id = str(terms[0]).strip()
        root = variables.get("playbook_dir")
        if not root:
            raise AnsibleError("design: 'playbook_dir' is unavailable")

        payload = self._sub("applications", [], variables, lazy=True)
        applications = {
            role: payload[role]
            for role in (DESIGN_PROVIDER, application_id)
            if role in payload
        }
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
            }
        ]
