from __future__ import annotations

from dataclasses import dataclass

from utils.domains.primary_domain import get_domain
from utils.tls.common import align_domain_to_consumer, resolve_enabled


@dataclass(frozen=True)
class RenderedPage:
    """A page of one application, as one of its vhosts serves it.

    Args:
        applications: merged applications tree.
        domains: the host's merged domain map.
        application_id: the application the page belongs to.
        protocol: scheme a provider on a TLS network answers on.
        vhost: the vhost being rendered; empty names the application's
            primary domain.
    """

    applications: dict
    domains: dict
    application_id: str
    protocol: str
    vhost: str | None

    def url_of(self, target_id: str) -> str:
        """
        Args:
            target_id: the provider application the page names.

        Returns:
            ``<scheme>://<host>`` with the host in the vhost's network and the
            scheme of that host, so a policy token matches what the page loads.
        """
        domain = align_domain_to_consumer(
            self.domains,
            target_id,
            get_domain(self.domains, target_id),
            consumer=self.application_id,
            variables={"domain": self.vhost} if self.vhost else None,
        )
        enabled = resolve_enabled(
            (self.applications or {}).get(target_id) or {},
            self.protocol == "https",
            primary_domain=domain,
        )
        return f"{'https' if enabled else 'http'}://{domain}"
