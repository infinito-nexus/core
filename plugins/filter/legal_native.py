from __future__ import annotations

from typing import Any

from utils.legal.facts import in_use
from utils.legal.native import entry_links, link_texts, redirects
from utils.legal.providers import named_by_hand


def _addresses(legal: Any) -> dict[str, Any]:
    return legal if isinstance(legal, dict) else {}


def legal_redirects(native_entry: Any, legal: Any, domain: str) -> list[dict[str, str]]:
    """
    Args:
        native_entry: ``legal.native_entry`` of the role behind the vhost.
        legal: the page addresses, ``service_provider.legal``.
        domain: the site of the vhost.

    Returns:
        ``{path, url}`` per address of the application the proxy redirects
        to a generated page; empty unless the route is ``redirect``.
    """
    return redirects(native_entry, _addresses(legal), str(domain))


def legal_entry_links(legal: Any, domain: str) -> list[dict[str, str]]:
    """
    Args:
        legal: the page addresses, ``service_provider.legal``.
        domain: the site the application serves.

    Returns:
        ``{topic, url}`` of the imprint, the privacy section of ``domain``
        and the cookie list, each only while it has a page; a role with
        route ``setting`` writes them into its application's options.
    """
    return entry_links(_addresses(legal), str(domain))


def legal_in_use(
    applications: dict[str, Any], application_id: str, instance: dict[str, Any]
) -> dict[str, Any]:
    """
    Args:
        applications: the merged ``applications`` tree.
        application_id: the role behind the vhost.
        instance: the merged ``service_provider`` mapping.

    Returns:
        The declaration of the role as ``utils.legal.facts.in_use`` returns it.
    """
    return in_use(
        applications[application_id], application_id in named_by_hand(instance)
    )


class FilterModule:
    def filters(self):
        return {
            "legal_redirects": legal_redirects,
            "legal_entry_links": legal_entry_links,
            "legal_link_texts": link_texts,
            "legal_in_use": legal_in_use,
        }
