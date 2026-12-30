"""Ansible lookup: crawler protection of the front proxy.

API (STRICT):
  - {{ lookup('crawlers', application_id) }}  -> dict, the rules of one
    application as ``utils.roles.applications.services.crawlers`` returns them;
    ``active`` is False when the application is not protected
  - {{ lookup('crawlers') }}                  -> dict of the host, ``check``:
    whether a deployed application puts the check page before its pages, and
    ``check_domains``: the domains of those applications on every network
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.cache.base import _render_with_templar
from utils.roles.applications.config import get
from utils.roles.applications.services.crawlers import (
    crawlers_path,
    get_crawlers_config,
    is_check_enabled,
)
from utils.roles.entity.name import entity_name


def _domains_of(entry: Any) -> list[str]:
    """
    Args:
        entry: an application's entry of ``lookup('domains')``: a domain, a
            list of domains or a ``{key: domain}`` mapping.

    Returns:
        Its domains as a flat list.
    """
    if isinstance(entry, str):
        return [entry]
    values = entry.values() if isinstance(entry, dict) else entry or []
    return [domain for value in values for domain in _domains_of(value)]


class LookupModule(LookupBase):
    def _lookup(self, name: str, variables: dict[str, Any]) -> Any:
        return lookup_loader.get(
            name, loader=self._loader, templar=getattr(self, "_templar", None)
        ).run([], variables=variables)[0]

    def _block(
        self, applications: dict[str, Any], application_id: str, variables: dict
    ) -> Any:
        """
        Args:
            applications: the merged applications, unrendered while the
                applications payload itself renders.
            application_id: the application to protect.
            variables: the templating context of the lookup.

        Returns:
            Its rendered ``crawlers`` block, empty when it declares none.
        """
        return _render_with_templar(
            get(
                applications=applications,
                application_id=application_id,
                config_path=crawlers_path(application_id),
                strict=False,
                default={},
                skip_missing_app=True,
            ),
            templar=getattr(self, "_templar", None),
            variables=variables,
            raw_applications=applications,
        )

    def _host(self, variables: dict[str, Any]) -> dict[str, Any]:
        """
        Args:
            variables: the templating context of the lookup.

        Returns:
            ``{"check": bool, "check_domains": [domain, ...]}``.
        """
        applications = self._lookup("applications_current_play", variables)
        checked = [
            application_id
            for application_id in sorted(applications)
            if is_check_enabled(self._block(applications, application_id, variables))
        ]
        domains = self._lookup("domains", variables) if checked else {}
        return {
            "check": bool(checked),
            "check_domains": sorted(
                {
                    domain
                    for application_id in checked
                    for domain in _domains_of(domains[application_id])
                }
            ),
        }

    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        terms = terms or []
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        if not terms:
            return [self._host(vars_)]
        application_id = str(terms[0]).strip()
        if len(terms) != 1 or not application_id:
            raise AnsibleError("crawlers: takes one application_id or no term")

        applications = self._lookup("applications", vars_)
        block = self._block(applications, application_id, vars_)
        if not block:
            return [{"app": application_id, "active": False}]
        entity = entity_name(application_id)
        try:
            return [
                get_crawlers_config(
                    {
                        **applications,
                        application_id: {"services": {entity: {"crawlers": block}}},
                    },
                    application_id,
                )
            ]
        except (TypeError, ValueError) as exc:
            raise AnsibleError(f"crawlers: {exc}") from exc
