from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.networks.reachability import network_of, role_handover
from utils.roles.applications.config import get
from utils.roles.applications.services.opt_out import service_opt_outs
from utils.tls.common import iter_domains


def _to_list(x: Any) -> list[str]:
    if x is None:
        return []
    if isinstance(x, str):
        return [x]
    if isinstance(x, (list, tuple, set)):
        out: list[str] = []
        for v in x:
            if isinstance(v, (list, tuple, set)):
                out.extend(_to_list(v))
            elif isinstance(v, str):
                out.append(v)
            elif isinstance(v, Mapping):
                out.extend(_to_list(list(v.values())))
        return out
    if isinstance(x, Mapping):
        out = []
        for v in x.values():
            out.extend(_to_list(v))
        return out
    return []


def _selection_from(group_names: Any) -> set[str]:
    if isinstance(group_names, (list, set, tuple)):
        return {str(x) for x in group_names if str(x)}
    if isinstance(group_names, str):
        return {g.strip() for g in group_names.split(",") if g.strip()}
    return set()


class LookupModule(LookupBase):
    """Return domains the CSP probe should skip.

    Skips canonical domains owned by a disabled service: a
    service entry may declare ``domains: [<canonical key>, ...]``; when its
    ``enabled`` resolves falsy those canonicals get no vhost (e.g. the
    seaweedfs filer/master frontend on an onion node), so probing them can
    only fail. Also skips the siblings of a ``reachability.handover`` role
    outside its canonical network, and every domain of an application that
    switches ``hlth_csp`` off for itself.
    """

    def _service_disabled_domains(self, applications: Mapping, app_id: str) -> set[str]:
        services = get(applications, app_id, "services", strict=False, default={})
        canonical = get(
            applications, app_id, "domains.canonical", strict=False, default={}
        )
        if not isinstance(services, Mapping) or not isinstance(canonical, Mapping):
            return set()
        templar = getattr(self, "_templar", None)
        skip: set[str] = set()
        for svc in services.values():
            if not isinstance(svc, Mapping) or "domains" not in svc:
                continue
            enabled = svc.get("enabled", True)
            if isinstance(enabled, str) and templar is not None:
                enabled = templar.template(enabled)
            if enabled:
                continue
            for key in _to_list(svc.get("domains")):
                domain = canonical.get(key)
                if isinstance(domain, str) and "{{" in domain and templar is not None:
                    domain = templar.template(domain)
                if isinstance(domain, str) and domain:
                    skip.add(domain)
        return skip

    def _lookup(self, name: str, variables: dict[str, Any] | None) -> Any:
        return lookup_loader.get(
            name,
            loader=self._loader,
            templar=getattr(self, "_templar", None),
        ).run(
            [],
            variables=variables
            or getattr(self._templar, "available_variables", {})
            or {},
        )[0]

    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[list[str]]:
        applications = self._lookup("applications", variables)

        if not isinstance(applications, Mapping):
            return [[]]

        selection = _selection_from(kwargs.get("group_names"))
        selected = [app for app in applications if not selection or app in selection]

        skip: set[str] = set()
        for app_id in selected:
            skip |= self._service_disabled_domains(applications, app_id)

        opted_out = service_opt_outs(applications, "hlth_csp", selected)
        handover = _handover_apps(applications, selected)
        if opted_out or handover:
            skip |= _owned_skips(self._lookup("domains", variables), opted_out, handover)

        return [sorted(skip)]


def _handover_apps(applications: Mapping, selected: list[str]) -> list[str]:
    return [
        app
        for app in selected
        if role_handover(
            {"networks": get(applications, app, "networks", strict=False, default={})},
            app=app,
        )
    ]


def _owned_skips(domains: Mapping, opted_out: list[str], handover: list[str]) -> set[str]:
    """Args:
        domains: the domains lookup, application id to its domains.
        opted_out: applications that switch hlth_csp off for themselves.
        handover: applications with a reachability handover.

    Returns:
        Every domain of an opted-out application, and the domains of a
        handover application outside the network of its first domain.
    """
    skip: set[str] = set()
    for app_id in opted_out:
        skip.update(iter_domains(domains.get(app_id)))
    for app_id in handover:
        names = list(iter_domains(domains.get(app_id)))
        if names:
            canonical = network_of(names[0])
            skip.update(name for name in names if network_of(name) != canonical)
    return skip
