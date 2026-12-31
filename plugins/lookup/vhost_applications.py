from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.domains.served import served_owners
from utils.tls.common import (
    DomainNotFoundError,
    iter_domains,
    norm_domain,
    redirect_targets,
    resolve_term,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


def vhost_applications(
    domains: dict[str, Any],
    names: Iterable[str],
    *,
    applications: Mapping[str, Any],
    redirects: Mapping[str, str],
    served: Mapping[str, str],
) -> dict[str, str]:
    """Return the application of every vhost name.

    Args:
        domains: the host's merged domain map, network siblings included.
        names: further vhost names, such as redirect sources, served names
            and ``www.`` variants.
        applications: the merged applications, whose aliases ``names`` may use.
        redirects: ``{source: target}`` of the redirect vhosts.
        served: ``{served name: application id}``.

    Returns:
        ``{vhost name: application id}`` in name order, every name once and in
        lower case. A redirect source that is no domain of an application
        belongs to the application of its target. A name that resolves to no
        application is left out.

    Raises:
        AnsibleError: two applications claim one of ``names``.
    """
    table = {
        norm_domain(name): app_id
        for app_id, value in domains.items()
        for name in iter_domains(value)
    }
    for name in map(norm_domain, names):
        if name in table:
            continue
        with contextlib.suppress(DomainNotFoundError):
            table[name], _ = resolve_term(
                name,
                domains=domains,
                applications=applications,
                redirects=dict(redirects),
                served=dict(served),
                forced_mode="domain",
                err_prefix="vhost_applications",
            )
    return dict(sorted(table.items()))


class LookupModule(LookupBase):
    def run(self, terms, variables: dict[str, Any] | None = None, **_kwargs):
        """Return the application of every vhost name of every role.

        Args:
            terms: none.
            variables: host variables; ``CURRENT_PLAY_DOMAINS_ALL`` adds the
                redirect sources, the served names and the ``www.`` variants.
        """
        if terms:
            raise AnsibleError("lookup('vhost_applications') expects no terms")
        templar = getattr(self, "_templar", None)
        variables = variables or getattr(templar, "available_variables", {}) or {}

        def _run(name: str, **options: Any) -> Mapping[str, Any]:
            return lookup_loader.get(name, loader=self._loader, templar=templar).run(
                [], variables=variables, **options
            )[0]

        return [
            vhost_applications(
                _run("domains"),
                variables.get("CURRENT_PLAY_DOMAINS_ALL") or [],
                applications=_run("applications", lazy=True),
                redirects=redirect_targets(variables),
                served=served_owners(variables),
            )
        ]
